#!/usr/bin/env python3
"""4.INIX-598: translate the AIR functions of a metallib to Vulkan SPIR-V, so Metal shaders run on Linux (scripts/metal-linux/README in docs/research/inix-598-metal-on-linux.md).

  python3 -I scripts/metal-linux/air2spv.py LIB.metallib OUTDIR      writes OUTDIR/<function>.spv and OUTDIR/library.txt (the reflection the runtime reads)
  python3 -I scripts/metal-linux/air2spv.py --implicit-tile-imageblock LIB.metallib OUTDIR  enables offline tile translation
  python3 -I scripts/metal-linux/air2spv.py --asm LIB.metallib NAME  prints the SPIR-V assembly of one function

Route: metallib (metal.parse) -> AIR bitcode -> llvm-dis (LLVM 17+, opaque pointers) -> llparse -> this translator -> SPIR-V assembly -> spirv-as -> spirv-val (Vulkan 1.3).
Model (see the research doc for the reasons):
  - device and constant pointers are 64-bit GPU addresses (PhysicalStorageBuffer64); buffers, textures and samplers reach a function through a per-stage table of
    64-bit entries whose address is in push constants (slots 0-30 buffers, 31-158 textures, 159-174 samplers); textures and samplers are indices into bindless arrays;
  - threadgroup, private (alloca), program-scope and payload memory are arrays of 32-bit words addressed by byte offsets;
  - phis go through Function variables; the CFG is restructured (loop header, continue and merge blocks; selection merges at post-dominators);
  - function constants are specialisation constants with the Metal index as SpecId; threadgroup sizes are specialisation constants (LocalSizeId);
  - mesh outputs are staged in workgroup memory and written after SetMeshOutputsEXT; object shaders end in EmitMeshTasksEXT.
Anything outside this model raises Unsupported, so a function is translated correctly or refused.
"""
import collections, itertools, math, os, re, struct, subprocess, sys, tempfile
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass
from functools import partial
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "appletools"))
import llparse

# table layout and spec ids shared with the runtime (examples/metal-linux/inixmtl.c)
SLOT_TEX, SLOT_SMP, SLOT_FLAGS, SLOT_WINDOW, SLOT_MATH, SLOT_LO, SLOT_HI = 31, 159, 175, 176, 177, 178, 179
SLOT_VISIBLE_ERROR = 180  # command status word for unbound direct visible calls
SLOT_TILE_TGMEM = 181     # per-layer base address of persistent tile threadgroup memory
SLOT_TILE_TGMEM_STRIDE = 182  # per-tile byte stride of persistent tile threadgroup memory
SLOT_TILE_TGMEM_OFF = 183     # +slot (0-7): byte offset of [[threadgroup(slot)]] in tile memory
# SLOT_MATH: address of the runtime's tables of Apple's float functions (runtime/applef32.bin.z, made by applef32_tables.py; byte offsets below). 2-bit entries for the
# reciprocal (2^23, by mantissa), reciprocal square root (2^24, by exponent parity and mantissa) and exp2 (2^23, by fraction); 4-bit entries for log2 over [1, 2), [0.5, 1)
# and [2, 2 + 1/16). Each entry is Apple's result minus the reference (the apple_* functions below compute it in double, with additions and multiplications only).
MATH_RCP, MATH_RSQRT, MATH_EXP2, MATH_LOG0, MATH_LOGM1, MATH_LOG1 = 0, 0x200000, 0x600000, 0x800000, 0xC00000, 0x1000000
SLOT_RTREAD = SLOT_TEX + 127    # the copy of the colour attachment a programmable-blending fragment function reads
LEVEL_STRIDE, LEVEL_VIEWS = 4096, 16   # Storage descriptor for mip L: index + L * MAX_TEX (runtime MAX_LEVEL_VIEWS = 16).
UINT_VIEW_STRIDE, SMP_STRIDE = 4096, 256   # 11.INIX-722: RGBA16Uint sampled view of an RGBA16Float texture = index + UINT_VIEW_STRIDE (MAX_TEX); nearest integer-border twin of sampler index = index + SMP_STRIDE (MAX_SMP)
SPEC_WG = 0x40000000            # +0, +1, +2: threads per threadgroup x, y, z
SPEC_TG_WORDS = 0x40000010      # words of threadgroup memory (static + dispatch-time)
SPEC_TG_BASE = 0x40000020       # +slot: byte offset of [[threadgroup(slot)]]
SPEC_CSMP = 0x40000040          # +k: bindless index of the runtime's sampler for constexpr sampler k
SPEC_FCDEF = 0x40010000         # +index: true when the pipeline was given a value for function constant `index` (is_function_constant_defined)
SPEC_FCVEC = 0x40020000         # +4*index+k (k 1-3): word k of a uint4 function constant (word 0 is SpecId `index`; 10.INIX-720)
SPEC_RTREAD = 0x40000061        # declared by a fragment function that reads its colour attachment (see render_target_input)
SPEC_SAMPLES = 0x40000063       # samples per pixel of the render pass, set by the runtime (get_num_samples; 10.INIX-717)
SPEC_RTREADALL = 0x40000064     # declared by a fragment function that reads a colour attachment other than 0, or one a function constant picks (10.INIX-719)
SPEC_GEN_XOR = 0x40000065       # 11.INIX-950: top two bits (0..3) shared by the device's buffer addresses, XOR-ed with GEN_TAG in to_gen and gen_dispatch
SPEC_IMAGEBLOCK = 0x40000066    # +0, +1: imageblock width and height
SLOT_RTREADALL = SLOT_TEX + 117  # +k (0-7): the copy of colour attachment k, when the fragment function declares SPEC_RTREADALL
SPEC_SHBLEND = 0x40000062       # the blend state when the shader blends (see shader_blend): 0 off; bit 0 on, then 5-bit factors and 3-bit operations, then the write mask
SLOT_BLENDK = SLOT_TEX + 125    # address of the blend colour (four floats), set by the runtime when the shader blends
SLOT_BLENDIMG = SLOT_TEX + 126  # the colour attachment itself, as a storage image, when the shader blends
SPEC_UNORM8 = 0x40000060        # true when the colour attachment is 8-bit unorm and not blended: the shader does Apple's float to unorm conversion itself (see snap_unorm8)
SLOT_TESSF = SLOT_TEX + 125     # vertex table, tessellation draws: address of the factor buffer (setTessellationFactorBuffer, offset included)
SLOT_TESSP = SLOT_TEX + 126     # vertex table, tessellation draws: patchStart (low 32 bits) and the factor buffer's instance stride in bytes (high 32 bits)
SLOT_TESSB = SLOT_TEX + 127     # vertex table, tessellation draws: baseInstance
SPEC_A8_TARGETS = 0x40000088    # bit loc selects an alpha-only colour attachment
SPEC_UNORM8X = 0x40000080       # +loc (1-7): SPEC_UNORM8 for colour attachment loc (10.INIX-714)
SPEC_TESS = 0x40000070          # generated control shader: +0 partition mode (MTLTessellationPartitionMode), +1 max factor (float bits), +2 factor step function
SMPX_TAG = 1 << 62   # 10.INIX-721: marks a constexpr sampler's index in an "smpx" value (a sampler argument's handle otherwise; see csmp_choice)
GEN_TAG = {"global": 1 << 62, "private": 2 << 62, "threadgroup": 3 << 62}   # 10.INIX-721: the top bits of a "gen" pointer that name its word array (none: a buffer address)
SAFE_STAGES = ("kernel", "vertex", "fragment")   # the stages INIX_AIR_LOOP_LIMIT and INIX_AIR_CONTAIN cover
PC_TABLE = {"kernel": 0, "vertex": 0, "object": 0, "fragment": 1, "mesh": 2}   # push-constant member that holds the stage's table address
STAGES = {"air.kernel": "kernel", "air.vertex": "vertex", "air.fragment": "fragment", "air.mesh": "mesh", "air.object": "object"}
VISIBLE_REF_SUFFIX = ".MTL_VISIBLE_FN_REF"
MODEL = {"kernel": "GLCompute", "vertex": "Vertex", "fragment": "Fragment", "mesh": "MeshEXT", "object": "TaskEXT"}


# Fast-math contraction of a * b + c. "device": leave it to the Vulkan compiler (RADV and lavapipe differ); "none": never (NoContraction); "fuse": always.
# Apple's compiler fuses a * b + c under fast math (measured against the Mac captures of 4.INIX-598), so "fuse" is the default.
CONTRACT = os.environ.get("INIX_AIR_CONTRACT", "fuse")
# How a fused multiply-add is written: "fma" (GLSL Fma) or "wide" (multiply and add in the next wider float type). The runtime picks "wide" on CPU devices.
FMA = os.environ.get("INIX_AIR_FMA", "fma")
# Float division: "wide" divides in double (the runtime picks it when the device has shaderFloat64), "native" uses OpFDiv.
DIV = os.environ.get("INIX_AIR_DIV", "native")
# The runtime selects the device's derivative extension and reports whether it enabled shaderResourceMinLod.
COMPUTE_DERIVATIVES_EXT = os.environ.get("INIX_AIR_COMPUTE_DERIVATIVES_EXT", "KHR")
RESOURCE_MIN_LOD = os.environ.get("INIX_AIR_RESOURCE_MIN_LOD", "1") != "0"
# Offline translation keeps Metal's denormal modes. The runtime supplies the device properties.
DENORM_PRESERVE_16 = os.environ.get("INIX_AIR_DENORM_PRESERVE_16", "1") != "0"
DENORM_PRESERVE_64 = os.environ.get("INIX_AIR_DENORM_PRESERVE_64", "1") != "0"
# How the threads of a simdgroup make their copies of a simdgroup_matrix equal after writing their own elements: "shuffle" (subgroup shuffles; needs 32-wide
# subgroups) or "scratch" (threadgroup memory and barriers). The runtime picks "scratch" on devices whose subgroups are narrower than 32.
MAT_SYNC = os.environ.get("INIX_AIR_MATSYNC", "shuffle")
# Order of the eight products of a multiply-accumulate element: "chain" (c, then one fused multiply-add per product) or "dot" (fused dot product, then + c).
# "coopmat" (4.INIX-644, for speed only) does a multiply-accumulate with half inputs as one 16x16x16 VK_KHR_cooperative_matrix tile (the 8x8 matrices padded with zeros
# through threadgroup memory) and every other one as "chain". It needs 32-wide subgroups, and its rounding is not Apple's (docs/research/inix-644-metal-coopmat.md), so the
# runtime sets it only when INIX_MTL_COOPMAT=1 and the device has the tile.
MMA_ORDER = os.environ.get("INIX_AIR_MMA", "chain")
# Which elements of an 8x8 simdgroup_matrix lane l owns (thread_elements()[0] and [1]), as row-major indices. Measured by fx617.metal (fx_mat_layout).
def _mat_own(l):
    q = l >> 3; r = (q >> 1) * 4 + ((l >> 1) & 3); c = (q & 1) * 4 + (l & 1) * 2
    return (r * 8 + c, r * 8 + c + 1)
MAT_OWN = [_mat_own(l) for l in range(32)]
MAT_OWNER = {e: (l, k) for l in range(32) for k, e in enumerate(MAT_OWN[l])}
# Two safety modes for corpus runs, where made-up inputs drive shaders into states their authors never allow. Both are off by default, and the gate never sets them, because an answer
# from a stopped or contained function means nothing. Kernel, vertex and fragment functions only. 4.INIX-613 has the reasons: a GPU page fault or an endless loop costs a ring reset.
# INIX_AIR_LOOP_LIMIT=N counts loop iterations across the invocation and returns after N, writing 1 to word 0 at the address in table slot SLOT_FLAGS.
# INIX_AIR_CONTAIN=M (a mask, 2^k - 1) confines each device or constant access to the window whose base, aligned to M + 1, is in table slot SLOT_WINDOW, and each word-array access to
# its array. An access that had to be moved writes 1 to word 1 at SLOT_FLAGS when the function ends.
LOOP_LIMIT = int(os.environ.get("INIX_AIR_LOOP_LIMIT", "0"))
CONTAIN = int(os.environ.get("INIX_AIR_CONTAIN", "0"))
# 4.INIX-649: bounds containment for the shipping path. The runtime sets INIX_AIR_BOUNDS when INIX_MTL_BOUNDS is on and every buffer lives in one arena. Each device or constant
# access, in every stage, is clamped into [lo, hi] (table slots SLOT_LO and SLOT_HI: the arena's first address and its end minus a guard larger than any single access), so an
# address outside the arena lands in one of its two unallocated guards instead of unmapped memory: no GPU page fault. An address inside the arena but outside its own buffer is not
# caught. Word arrays are not clamped (on the GPUs this targets, threadgroup and private memory cannot page-fault). INIX_AIR_BOUNDS=2 also flags a clamped access in
# word 1 at SLOT_FLAGS, as INIX_AIR_CONTAIN does (kernel, vertex and fragment functions); that is for corpus runs. INIX_AIR_CONTAIN takes precedence when both are set.
BOUNDS = int(os.environ.get("INIX_AIR_BOUNDS", "0"))


class Unsupported(Exception):
    pass


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# AIR data layout (target datalayout of air64): sizes and alignments
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
VEC_ALIGN = {16: 2, 24: 4, 32: 4, 48: 8, 64: 8, 96: 16, 128: 16, 192: 32, 256: 32, 512: 64, 1024: 128, 2048: 256}


def size_align(t):
    k = t[0]
    if k == "int": n = max(1, (t[1] + 7) // 8); return n, n
    if k in ("half", "bfloat"): return 2, 2
    if k == "float": return 4, 4
    if k == "double": return 8, 8
    if k == "ptr": return 8, 8
    if k == "vec":
        es, _ = size_align(t[2]); bits = es * 8 * t[1]
        al = VEC_ALIGN.get(bits)
        if al is None: raise Unsupported(f"vector layout {t}")
        return -(-es * t[1] // al) * al, al
    if k == "array":
        es, ea = size_align(t[2]); return es * t[1], ea
    if k == "struct":
        off, al = 0, 1
        for e in t[1]:
            es, ea = size_align(e)
            if not t[2]: off = -(-off // ea) * ea; al = max(al, ea)
            off += es
        if not t[2]: off = -(-off // al) * al
        return off, (1 if t[2] else al)
    raise Unsupported(f"layout of {t}")


def field_offset(t, i):
    off = 0
    for j, e in enumerate(t[1]):
        es, ea = size_align(e)
        if not t[2]: off = -(-off // ea) * ea
        if j == i: return off
        off += es
    raise Unsupported("field index")


def scalars(t, base=0):
    """Flatten a type into (byte offset, scalar type) pairs, for word-array memory."""
    k = t[0]
    if k in ("int", "half", "bfloat", "float", "double", "ptr"): return [(base, t)]
    if k == "vec":
        es, _ = size_align(t[2]); return [(base + i * es, t[2]) for i in range(t[1])]
    if k == "array":
        es, _ = size_align(t[2]); return [x for i in range(t[1]) for x in scalars(t[2], base + i * es)]
    if k == "struct": return [x for i, e in enumerate(t[1]) for x in scalars(e, base + field_offset(t, i))]
    raise Unsupported(f"memory type {t}")


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# SPIR-V module builder (assembly text for spirv-as)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def fhex(v, w):
    if w == 32: v = struct.unpack("<f", struct.pack("<f", v))[0]
    elif w == 16: v = struct.unpack("<e", struct.pack("<e", v))[0]
    if v != v: return {16: "0x1.8p+16", 32: "0x1.8p+128", 64: "0x1.8p+1024"}[w]
    if v in (float("inf"), float("-inf")): return ("-" if v < 0 else "") + ("0x1p+128" if w == 32 else "0x1p+1024" if w == 64 else "0x1p+16")
    return v.hex()


class Spv:
    def __init__(self):
        self.caps = {"Shader", "Int64", "PhysicalStorageBufferAddresses"}
        self.exts = set()
        self.n = 0
        self.types, self.consts = {}, {}
        self.decl, self.annot, self.names, self.modes = [], [], [], []
        self.globals = []          # ids of module-scope variables (entry interface)
        self.func_text = []
        self.glsl = "%glsl"

    def id(self, hint="v"):
        self.n += 1; return f"%{hint}{self.n}"

    def t(self, ty):
        if ty in self.types: return self.types[ty]
        k = ty[0]
        if k == "void": i = "%void"; line = f"{i} = OpTypeVoid"
        elif k == "bool": i = "%bool"; line = f"{i} = OpTypeBool"
        elif k == "int":
            i = f"%u{ty[1]}"; line = f"{i} = OpTypeInt {ty[1]} 0"
            if ty[1] == 8: self.caps.add("Int8")
            if ty[1] == 16: self.caps.add("Int16")
        elif k == "sint": i = f"%s{ty[1]}"; line = f"{i} = OpTypeInt {ty[1]} 1"   # signed: only where SPIR-V asks for it (texel offsets)
        elif k == "float":
            i = f"%f{ty[1]}"; line = f"{i} = OpTypeFloat {ty[1]}"
            if ty[1] == 16: self.caps.add("Float16")
            if ty[1] == 64: self.caps.add("Float64")
        elif k == "vec": e = self.t(ty[2]); i = self.id("vec"); line = f"{i} = OpTypeVector {e} {ty[1]}"
        elif k == "struct": ms = " ".join(self.t(m) for m in ty[1]); i = self.id("st"); line = f"{i} = OpTypeStruct {ms}"
        elif k == "array":
            e = self.t(ty[2]); ln = ty[1] if isinstance(ty[1], str) else self.c(("int", 32), ty[1])
            i = self.id("arr"); line = f"{i} = OpTypeArray {e} {ln}"
        elif k == "rtarray": e = self.t(ty[1]); i = self.id("rta"); line = f"{i} = OpTypeRuntimeArray {e}"
        elif k == "ptr": p = self.t(ty[2]); i = self.id("ptr"); line = f"{i} = OpTypePointer {ty[1]} {p}"
        elif k == "fn": r = self.t(ty[1]); ps = " ".join(self.t(x) for x in ty[2]); i = self.id("fn"); line = f"{i} = OpTypeFunction {r} {ps}".rstrip()
        elif k == "image":   # ("image", sampled type, Dim, 1 sampled or 2 storage[, arrayed])
            st = self.t(ty[1]); i = self.id("img"); line = f"{i} = OpTypeImage {st} {ty[2]} {ty[6] if len(ty) > 6 else 0} {ty[4] if len(ty) > 4 else 0} {ty[5] if len(ty) > 5 else 0} {ty[3]} Unknown"
        elif k == "formatted_image":
            st = self.t(ty[1]); i = self.id("img")
            arrayed = ty[3] if len(ty) > 3 else 0
            line = f"{i} = OpTypeImage {st} 2D 0 {arrayed} 0 2 {ty[2]}"
        elif k == "sampler": i = "%sampler"; line = f"{i} = OpTypeSampler"
        elif k == "sampledimage": im = self.t(ty[1]); i = self.id("simg"); line = f"{i} = OpTypeSampledImage {im}"
        elif k == "coopmat":   # ("coopmat", element type, use: 0 MatrixA, 1 MatrixB, 2 Accumulator), 16x16 at subgroup scope
            e = self.t(ty[1]); i = self.id("cm"); u32 = ("int", 32)
            line = f"{i} = OpTypeCooperativeMatrixKHR {e} {self.c(u32, 3)} {self.c(u32, 16)} {self.c(u32, 16)} {self.c(u32, ty[2])}"
            # SPIR-V requires the Vulkan memory model with cooperative matrices, so only a function that uses one gets it (and device scope for its atomics and barriers)
            self.caps |= {"CooperativeMatrixKHR", "VulkanMemoryModel", "VulkanMemoryModelDeviceScope"}; self.exts.add("SPV_KHR_cooperative_matrix")
        else: raise Unsupported(f"spv type {ty}")
        self.decl.append(line); self.types[ty] = i
        return i

    def c(self, ty, v):
        key = ("c", ty, v)
        if key in self.consts: return self.consts[key]
        k = ty[0]
        if k == "bool":
            i = self.id("true" if v else "false"); line = f"{i} = OpConstant{'True' if v else 'False'} {self.t(ty)}"
        elif k == "int":
            v &= (1 << ty[1]) - 1; i = self.id(f"c{ty[1]}_"); line = f"{i} = OpConstant {self.t(ty)} {v}"
        elif k == "sint": i = self.id(f"s{ty[1]}_"); line = f"{i} = OpConstant {self.t(ty)} {v}"
        elif k == "float": i = self.id("cf"); line = f"{i} = OpConstant {self.t(ty)} {fhex(v, ty[1])}"
        else: raise Unsupported(f"constant of {ty}")
        self.decl.append(line); self.consts[key] = i
        return i

    def composite(self, ty, parts):
        key = ("cc", ty, tuple(parts))
        if key in self.consts: return self.consts[key]
        i = self.id("cc"); self.decl.append(f"{i} = OpConstantComposite {self.t(ty)} {' '.join(parts)}"); self.consts[key] = i
        return i

    def null(self, ty):
        key = ("null", ty)
        if key not in self.consts: i = self.id("null"); self.decl.append(f"{i} = OpConstantNull {self.t(ty)}"); self.consts[key] = i
        return self.consts[key]

    def undef(self, ty):
        key = ("undef", ty)
        if key not in self.consts: i = self.id("undef"); self.decl.append(f"{i} = OpUndef {self.t(ty)}"); self.consts[key] = i
        return self.consts[key]

    def var(self, sc, ty, hint="g", init=None):
        i = self.id(hint)
        self.decl.append(f"{i} = OpVariable {self.t(('ptr', sc, ty))} {sc}" + (f" {init}" if init else ""))
        self.globals.append(i)
        return i

    def text(self, model, entry, name="main"):
        out = [f"OpCapability {c}" for c in sorted(self.caps)] + [f'OpExtension "{e}"' for e in sorted(self.exts)]
        out += [f'{self.glsl} = OpExtInstImport "GLSL.std.450"', "OpMemoryModel PhysicalStorageBuffer64 " + ("Vulkan" if "VulkanMemoryModel" in self.caps else "GLSL450"),
                f'OpEntryPoint {model} {entry} "{name}" ' + " ".join(self.globals)]
        out += self.modes + self.names + self.annot + self.decl + self.func_text
        return "\n".join(out) + "\n"


# LLVM SPIR-V scalar types
I1, I8, I16, I32, I64 = ("int", 1), ("int", 8), ("int", 16), ("int", 32), ("int", 64)
SB, SU32, SU64, SF32 = ("bool",), ("int", 32), ("int", 64), ("float", 32)
F16 = ("float", 16)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# metadata helpers
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def md_list(m, item):
    if item[0] == "ref": return m.md[int(item[1])]
    if item[0] == "tuple": return item[1]
    raise Unsupported(f"metadata {item}")


def md_kv(items):
    """An AIR argument tuple as (index or None, first tag, dict of tag -> following value(s), list of bare tags)."""
    strs = items
    d, tags = {}, []
    for j, it in enumerate(strs):
        if it[0] == "str":
            tags.append(it[1])
            nxt = strs[j + 1] if j + 1 < len(strs) else None
            if nxt is not None and nxt[0] in ("str", "int", "ref", "tuple", "global"):
                d.setdefault(it[1], nxt)
    return d, tags


def fixed_render_target_location(locop):
    if locop[0] == "int" and type(locop[1]) is int:
        return locop[1]
    if locop[0] == "str" and locop[1].removeprefix("-").isdecimal():
        return int(locop[1])
    return None


def patch_info(m, fname):
    """("triangle" | "quad", control points) for a post-tessellation vertex function (the fourth item of its air.vertex entry), else None."""
    for ref in m.named_md.get("air.vertex", []):
        node = m.md[ref]
        if node and node[0] == ("global", fname) and len(node) > 3:
            items = md_list(m, node[3])
            d = {items[j][1]: items[j + 1][1] for j in range(0, len(items) - 1) if items[j][0] == "str"}
            if "air.patch" in d: return d["air.patch"], d.get("air.patch_control_point", 0)
    return None


TESS_INSTANCE_LOC = 31   # the generated vertex shader hands InstanceIndex to the control shader at this location


def _tess_widen(t):
    """The vertex-input type that carries a control-point member of type T: 16-bit members are read as 32-bit values and narrowed (16-bit vertex inputs need a device feature)."""
    if t[0] == "vec": return ("vec", t[1], _tess_widen(t[2]))
    return (t[0], 32) if t in (("float", 16), ("int", 16)) else t


def tess_vertex_shader(members, locs):
    """Metal fetches a patch's control points itself; Vulkan runs a vertex shader for each. This one copies each control-point attribute from its vertex input to the output
    at the same location, and the instance index to TESS_INSTANCE_LOC for the control shader."""
    s = Spv(); s.caps = {"Shader"}
    main = s.id("main"); code = []
    def op(ty, name, *a):
        r = s.id(); code.append(f"{r} = {name} {s.t(ty)} {' '.join(a)}"); return r
    for mt, loc in zip(members, locs):
        wt = _tess_widen(mt)
        vin = s.var("Input", wt, "in"); s.annot.append(f"OpDecorate {vin} Location {loc}")
        vout = s.var("Output", mt, "out"); s.annot.append(f"OpDecorate {vout} Location {loc}")
        v = op(wt, "OpLoad", vin)
        if wt != mt: v = op(mt, "OpFConvert" if (mt[2] if mt[0] == "vec" else mt)[0] == "float" else "OpUConvert", v)
        code.append(f"OpStore {vout} {v}")
    iid = s.var("Input", SU32, "iid"); s.annot.append(f"OpDecorate {iid} BuiltIn InstanceIndex")
    oid = s.var("Output", SU32, "oiid"); s.annot.append(f"OpDecorate {oid} Location {TESS_INSTANCE_LOC}")
    code.append(f"OpStore {oid} {op(SU32, 'OpLoad', iid)}")
    ft = s.t(("fn", ("void",), ()))
    s.func_text = [f"{main} = OpFunction {s.t(('void',))} None {ft}", "%entry = OpLabel"] + code + ["OpReturn", "OpFunctionEnd"]
    s.caps.discard("Int64"); s.caps.discard("PhysicalStorageBufferAddresses")
    text = s.text("Vertex", main).replace("OpMemoryModel PhysicalStorageBuffer64 GLSL450", "OpMemoryModel Logical GLSL450")
    return text


def vary32(ty):
    """INIX_AIR_VARY32=1 (the runtime sets it on CPU devices): 16-bit vertex outputs and fragment inputs travel as 32-bit, converted on either side. llvmpipe's LLVM 20
    aborts ("Cannot emit physreg copy instruction") on a tessellation pipeline whose evaluation shader writes a half varying, and LLVM 23 does so on a vertex shader that
    writes a ushort one (mo-4zvmmv)."""
    if os.environ.get("INIX_AIR_VARY32") != "1": return ty
    wide = {("float", 16): SF32, ("int", 16): SU32}
    if ty[0] == "vec": return ("vec", ty[1], wide.get(ty[2], ty[2]))
    return wide.get(ty, ty)


def vary_convert(ty):
    """The conversion between a stage variable of type TY and its vary32 form. Bits that UConvert adds to a short are the ones it drops on the other side."""
    return "OpFConvert" if (ty[2] if ty[0] == "vec" else ty)[0] == "float" else "OpUConvert"


def tess_control_shader(members, locs, patch):
    """The tessellation control shader Metal does not have: it passes the control points through, and its first invocation reads the patch's factors from the factor buffer
    (MTLTessellationFactorFormat.half: three edge factors and an inside one for a triangle, four and two for a quad) and applies the pipeline's partition mode, maximum factor and
    step function (specialisation constants SPEC_TESS + 0..2; pow2, which Vulkan lacks, rounds up to a power of two with equal spacing)."""
    kind, n = patch
    tri = kind == "triangle"
    s = Spv(); s.caps.add("Tessellation")
    main = s.id("main"); code = []
    def op(ty, name, *a):
        r = s.id(); code.append(f"{r} = {name} {s.t(ty)} {' '.join(a)}"); return r
    def ext(ty, name, *a):
        r = s.id(); code.append(f"{r} = OpExtInst {s.t(ty)} %glsl {name} {' '.join(a)}"); return r
    def spec(hint, ty, default, sid):
        i = s.id(hint); s.decl.append(f"{i} = OpSpecConstant {s.t(ty)} {default}"); s.annot.append(f"OpDecorate {i} SpecId {sid}"); return i
    u32 = lambda v: s.c(SU32, v); u64 = lambda v: s.c(SU64, v)
    part = spec("part", SU32, 0, SPEC_TESS); maxf = spec("maxf", SF32, fhex(16.0, 32), SPEC_TESS + 1); step = spec("step", SU32, 0, SPEC_TESS + 2)
    invid = s.var("Input", SU32, "invid"); s.annot.append(f"OpDecorate {invid} BuiltIn InvocationId")
    prim = s.var("Input", SU32, "prim"); s.annot.append(f"OpDecorate {prim} BuiltIn PrimitiveId")
    outer = s.var("Output", ("array", 4, SF32), "outer"); s.annot += [f"OpDecorate {outer} BuiltIn TessLevelOuter", f"OpDecorate {outer} Patch"]
    inner = s.var("Output", ("array", 2, SF32), "inner"); s.annot += [f"OpDecorate {inner} BuiltIn TessLevelInner", f"OpDecorate {inner} Patch"]
    iin = s.var("Input", ("array", n, SU32), "iin"); s.annot.append(f"OpDecorate {iin} Location {TESS_INSTANCE_LOC}")
    pst = ("struct", (SU64,), "pc"); sid = s.t(pst); s.annot += [f"OpDecorate {sid} Block", f"OpMemberDecorate {sid} 0 Offset 0"]
    pc = s.var("PushConstant", pst, "pc")
    inv = op(SU32, "OpLoad", invid)
    for mt, loc in zip(members, locs):
        ci = s.var("Input", ("array", n, mt), "cin"); s.annot.append(f"OpDecorate {ci} Location {loc}")
        co = s.var("Output", ("array", n, mt), "cout"); s.annot.append(f"OpDecorate {co} Location {loc}")
        v = op(mt, "OpLoad", op(("ptr", "Input", mt), "OpAccessChain", ci, inv))
        code.append(f"OpStore {op(('ptr', 'Output', mt), 'OpAccessChain', co, inv)} {v}")
    first = op(SB, "OpIEqual", inv, u32(0))
    code += ["OpSelectionMerge %done None", f"OpBranchConditional {first} %fac %done", "%fac = OpLabel"]
    table = op(SU64, "OpLoad", op(("ptr", "PushConstant", SU64), "OpAccessChain", pc, u32(0)))
    def psb(addr, ty, align):
        p = op(("ptr", "PhysicalStorageBuffer", ty), "OpConvertUToPtr", addr)
        r = s.id(); code.append(f"{r} = OpLoad {s.t(ty)} {p} Aligned {align}"); return r
    slot = lambda k: psb(op(SU64, "OpIAdd", table, u64(8 * k)), SU64, 8)
    fbuf, pinfo, binst = slot(SLOT_TESSF), slot(SLOT_TESSP), slot(SLOT_TESSB)
    pstart = op(SU32, "OpUConvert", pinfo); stride = op(SU32, "OpUConvert", op(SU64, "OpShiftRightLogical", pinfo, u64(32)))
    inst = op(SU32, "OpISub", op(SU32, "OpLoad", op(("ptr", "Input", SU32), "OpAccessChain", iin, u32(0))), op(SU32, "OpUConvert", binst))
    per_patch = op(SB, "OpINotEqual", op(SU32, "OpBitwiseAnd", step, u32(1)), u32(0))
    per_inst = op(SB, "OpINotEqual", op(SU32, "OpBitwiseAnd", step, u32(2)), u32(0))
    pidx = op(SU32, "OpSelect", per_patch, op(SU32, "OpIAdd", pstart, op(SU32, "OpLoad", prim)), u32(0))
    poff = op(SU64, "OpIMul", op(SU64, "OpUConvert", pidx), u64(8 if tri else 12))
    ioff = op(SU64, "OpUConvert", op(SU32, "OpSelect", per_inst, op(SU32, "OpIMul", inst, stride), u32(0)))
    base = op(SU64, "OpIAdd", op(SU64, "OpIAdd", fbuf, poff), ioff)
    def half_to_float(word, j):
        # integer decode, no 16-bit floating point: llvmpipe's LLVM 20 aborts on UnpackHalf2x16 here ("Cannot emit physreg copy instruction")
        h = op(SU32, "OpBitwiseAnd", op(SU32, "OpShiftRightLogical", word, u32(16 * j)), u32(0xFFFF))
        sign = op(SU32, "OpShiftLeftLogical", op(SU32, "OpBitwiseAnd", h, u32(0x8000)), u32(16))
        e = op(SU32, "OpBitwiseAnd", op(SU32, "OpShiftRightLogical", h, u32(10)), u32(0x1F)); m = op(SU32, "OpBitwiseAnd", h, u32(0x3FF))
        mant = op(SU32, "OpShiftLeftLogical", m, u32(13))
        normal = op(SU32, "OpBitwiseOr", op(SU32, "OpShiftLeftLogical", op(SU32, "OpIAdd", e, u32(112)), u32(23)), mant)
        special = op(SU32, "OpBitwiseOr", u32(0x7F800000), mant)
        sub = op(SU32, "OpBitcast", op(SF32, "OpFMul", op(SF32, "OpConvertUToF", m), s.c(SF32, 2.0 ** -24)))
        bits = op(SU32, "OpSelect", op(SB, "OpIEqual", e, u32(0)), sub, op(SU32, "OpSelect", op(SB, "OpIEqual", e, u32(31)), special, normal))
        return op(SF32, "OpBitcast", op(SU32, "OpBitwiseOr", sign, bits))
    halves = []
    for w in range(2 if tri else 3):
        word = psb(op(SU64, "OpIAdd", base, u64(4 * w)), SU32, 4)
        halves += [half_to_float(word, 0), half_to_float(word, 1)]
    pow2 = op(SB, "OpIEqual", part, u32(0))
    def factor(f):
        m = ext(SF32, "FMin", f, maxf)
        r = ext(SF32, "Exp2", ext(SF32, "Ceil", ext(SF32, "Log2", ext(SF32, "FMax", m, s.c(SF32, 1.0)))))
        return op(SF32, "OpSelect", op(SB, "OpLogicalAnd", pow2, op(SB, "OpFOrdGreaterThan", f, s.c(SF32, 0.0))), r, m)
    edges, insides = (halves[0:3], halves[3:4]) if tri else (halves[0:4], halves[4:6])
    for k, f in enumerate(edges): code.append(f"OpStore {op(('ptr', 'Output', SF32), 'OpAccessChain', outer, u32(k))} {factor(f)}")
    for k, f in enumerate(insides): code.append(f"OpStore {op(('ptr', 'Output', SF32), 'OpAccessChain', inner, u32(k))} {factor(f)}")
    code += ["OpBranch %done", "%done = OpLabel"]
    s.modes.append(f"OpExecutionMode {main} OutputVertices {n}")
    ft = s.t(("fn", ("void",), ()))
    s.func_text = [f"{main} = OpFunction {s.t(('void',))} None {ft}", "%entry = OpLabel"] + code + ["OpReturn", "OpFunctionEnd"]
    return s.text("TessellationControl", main)


def entry_info(m, fname):
    for key, stage in STAGES.items():
        for ref in m.named_md.get(key, []):
            node = m.md[ref]
            if node and node[0] == ("global", fname):
                outs = md_list(m, node[1]) if len(node) > 1 else []
                ins = md_list(m, node[2]) if len(node) > 2 else []
                return stage, [md_list(m, o) for o in outs], [md_list(m, a) for a in ins]
    raise Unsupported(f"{fname} is not an entry point")


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# translation of one function
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class Block:
    __slots__ = ("name", "code", "term")
    def __init__(self, name, code=None, term=None): self.name, self.code, self.term = name, code or [], term
    # term: ("br", t) ("cond", cid, t, f) ("unreachable",) ("raw", text) -- raw ends the function (OpReturn, OpEmitMeshTasksEXT ...)


class Tx:
    def __init__(self, mod, fname, *, stitch_storage_output=None, implicit_tile_imageblock=False,
                 colour_variant=(0, 0), storage_image_format=None, instrument_safety=True, contain=None):
        self.m, self.fname = mod, fname
        self.stitch_storage_output = stitch_storage_output
        self.storage_image_format = storage_image_format
        self.bounds, self.loop_limit = (BOUNDS, LOOP_LIMIT) if instrument_safety else (0, 0)
        self._contain = contain if instrument_safety else False
        self.colour_variant = colour_variant
        self.mixed_colour = None
        self.rt_options = []   # (OpName, attachment, constant index, bit): output_options
        self.s = Spv()
        self.f = fold_aggregate_extracts(mod.funcs[fname])
        self.block_prefix = "B"
        self.ctor_gen_srcs = set()
        self.gen_comparison_srcs = set()
        self.stage, self.outs, self.ins = entry_info(mod, fname)
        self.patch = patch_info(mod, fname) if self.stage == "vertex" else None   # a post-tessellation vertex function: a Vulkan tessellation evaluation shader
        self.refl = []
        self.compute_derivatives = False
        self.discarded = None
        self.private_words = 0
        self.globals_words, self.global_off = 0, {}
        self.tg_static, self.tg_off = 0, {}
        self.matrix_scratch_bytes_per_simdgroup = 0
        self.fc = {}          # global name -> (index, name, type)
        self.csmp_state = {}  # constexpr sampler global -> its 64-bit AIR state word
        self.csmp = []        # constexpr sampler states in the order of their specialisation constants
        self.varyings = []    # (direction, name, var id)
        self.pc = None
        self.tex_arr = {}; self.smp_arr = None
        self.input_vars = {}
        self.wg_spec = None
        self.imageblock = None
        self.allow_implicit_tile_imageblock = implicit_tile_imageblock
        self.implicit_tile_access = None
        self.implicit_tile_subgroup32 = False
        self.tile_collective_width = 0
        self.tile_tg_args = {}
        self.extra_spec = []
        self.visible_tables = {}
        self.guard_visible_refs = False
        self.texel_only = set()

    # ---- helpers for emitting into the current block
    def e(self, line): self.cur.code.append(line)
    def op(self, ty, opname, *args):
        r = self.s.id(); self.e(f"{r} = {opname} {self.s.t(ty)} {' '.join(args)}".rstrip()); return r
    def u32(self, v): return self.s.c(SU32, v)
    def u64(self, v): return self.s.c(SU64, v)

    # ---- LLVM type -> SPIR-V type of an SSA value
    def sty(self, t, kind=None):
        k = t[0]
        if k == "int": return SB if t[1] == 1 else ("int", t[1])
        if k == "half": return ("float", 16)
        if k in ("float", "bfloat"): return SF32      # bfloat has no SPIR-V type: registers hold it as a float rounded to 8 bits of mantissa, memory as its 16 bits
        if k == "double": return ("float", 64)
        if k == "ptr": return SU64 if (kind or "addr64") in ("addr64", "gen", "smpx") else SU32
        if k == "vec":
            if t[1] == 64: return ("array", 64, self.sty(t[2]))   # an 8x8 simdgroup_matrix: the whole matrix in every thread (see matrix())
            if t[1] > 4: raise Unsupported(f"vector of {t[1]}")
            return ("vec", t[1], self.sty(t[2]))
        if k == "struct": return ("struct", tuple(self.sty(e) for e in t[1]), None)
        if k == "array": return ("array", t[1], self.sty(t[2]))
        raise Unsupported(f"value type {t}")

    # ---- constants
    def const(self, c, t=None):
        _, ty, kind, val = c
        st = self.sty(ty) if ty[0] != "ptr" else SU64
        if kind == "int": return self.s.c(st, val) if st != SB else self.s.c(SB, bool(val & 1))
        if kind == "bool": return self.s.c(SB, val) if st == SB else self.s.c(st, int(val))
        if kind == "fp": return self.s.c(st, val)
        if kind in ("undef", "poison"):
            return self.s.null(st) if st[0] in ("vec", "int", "float", "bool") else self.s.undef(st)
        if kind in ("zero", "null"): return self.s.null(st)
        if kind == "splat":
            e = self.const(val); return self.s.composite(st, [e] * ty[1])
        if kind in ("struct", "array") and self.tagged_fields(ty, c):
            elems = [self.aggregate_value(et, x) for (_, et), x in zip(member_list(ty), val)]
            return self.op(st, "OpCompositeConstruct", *elems)
        if kind in ("vec", "struct", "array"):
            if any(x[0] != "const" for x in val): raise Unsupported("aggregate contains an unsupported pointer constant")
            return self.s.composite(st, [self.const(x) for x in val])
        raise Unsupported(f"constant {kind}")

    # ---- pointer provenance
    def kinds(self):
        k = {}
        for i, (t, pn) in enumerate(self.f.params):
            if t[0] == "ptr": k[pn] = self.arg_kind[i]
        def kind_of(op):
            if op[0] == "local": return self.kind.get(op[1])
            if op[0] == "gep": return kind_of(op[1])
            if op[0] == "global":
                g = self.m.globals.get(op[1])
                if g is None: raise Unsupported(f"global {op[1]}")
                if op[1] in self.fc: return "fc"
                if op[1] in self.csmp_state: return "csmp"   # 10.INIX-721: a constexpr sampler, chosen at run time when a phi or select carries it (csmp_choice)
                return "threadgroup" if g["as"] == 3 else "global"
            if op[0] == "const" and op[2] in ("null", "undef", "poison", "zero"): return None
            return None
        self.kind_of = kind_of
        self.kind = self.kinds_fixpoint(dict(k), kind_of, "addr64")
        if any(self.tagged_fields(i.ty, i.args[0]) for _, b in self.f.blocks for i in b if i.op == "store"):
            # A pointer loaded from memory can carry a tag when this function stores tagged pointers.
            self.kind = self.kinds_fixpoint(dict(k), kind_of, "gen")
        for _, b in self.f.blocks:
            for i in b:
                if i.op == "store": self.tagged_fields(i.ty, i.args[0])

    def tagged_fields(self, ty, operand):
        """Index paths to tagged pointer fields. The empty path denotes a scalar pointer."""
        if ty[0] == "ptr":
            kind = self.kind_of(operand)
            if kind in GEN_TAG: self.gen_srcs.add(kind)
            return {()} if kind in GEN_TAG or kind == "gen" else set()
        if ty[0] not in ("struct", "array"): return set()
        if operand[0] == "local": return self.aggregate_tags.get(operand[1], set())
        if operand[0] == "const" and operand[2] in ("struct", "array"):
            types = ty[1] if ty[0] == "struct" else (ty[2],) * len(operand[3])
            return {(j,) + path for j, (et, elem) in enumerate(zip(types, operand[3])) for path in self.tagged_fields(et, elem)}
        return set()

    def aggregate_value(self, ty, operand):
        # Pointer members use the same 64-bit representation as pointers stored in memory.
        if ty[0] != "ptr": return self.val(operand)
        kind = self.kind_of(operand)
        if kind not in GEN_TAG and kind not in (None, "addr64", "gen"):
            raise Unsupported(f"aggregate with a {kind} pointer")
        return self.to_gen(operand, "gen")

    def check_ctor_stores(self):
        """Reject stores of values derived from tagged pointers across constructor boundaries."""
        # A path identifies a tainted field. The empty path covers the entire value.
        taint = {}

        def fields(operand):
            if operand[0] == "gep":
                return fields(operand[1])
            if operand[0] == "global" and operand[1] not in self.m.globals:
                return set()
            kind = self.kind_of(operand)
            if kind in GEN_TAG or kind == "gen":
                return {()}
            if operand[0] == "local":
                return taint.get(operand[1], set())
            if operand[0] == "const":
                if operand[2] in ("struct", "array", "vec"):
                    return {(j,) + p for j, elem in enumerate(operand[3]) for p in fields(elem)}
                if operand[2] == "splat" and fields(operand[3]):
                    return {()}
            return set()

        def vector_lanes(operand, width):
            paths = fields(operand)
            if () in paths:
                return set(range(width))
            return {p[0] for p in paths}

        def result_fields(i):
            if i.op == "load":
                # A load reads memory. Its address is separate from the value it reads.
                return self.aggregate_tags.get(i.res, set())
            if i.op == "insertvalue":
                idx = tuple(i.extra["idx"])
                return {p for p in fields(i.args[0]) if p[:len(idx)] != idx} | {
                    idx + p for p in fields(i.args[1])
                }
            if i.op == "extractvalue":
                idx = tuple(i.extra["idx"])
                return {p[len(idx):] for p in fields(i.args[0]) if p[:len(idx)] == idx or idx[:len(p)] == p}
            if i.op == "insertelement":
                vec, elem, idx = i.args
                width = i.ty[1]
                lanes = vector_lanes(vec, width)
                if idx[0] == "const" and idx[2] == "int":
                    lane = idx[3]
                    lanes.discard(lane)
                    if fields(elem):
                        lanes.add(lane)
                elif fields(elem) or fields(idx):
                    return {()}
                return {(lane,) for lane in lanes}
            if i.op == "extractelement":
                vec, idx = i.args
                lanes = vector_lanes(vec, i.extra["vec"][1])
                if idx[0] == "const" and idx[2] == "int":
                    return {()} if idx[3] in lanes else set()
                return {()} if lanes or fields(idx) else set()
            if i.op == "shufflevector":
                width = i.extra["src"][1]
                lanes = vector_lanes(i.args[0], width) | {width + lane for lane in vector_lanes(i.args[1], width)}
                return {(lane,) for lane, source in enumerate(i.extra["mask"]) if source in lanes}
            if i.op in ("phi", "freeze", "select"):
                args = i.args[1:] if i.op == "select" else i.args
                paths = {p for arg in args for p in fields(arg)}
                if i.op == "select" and fields(i.args[0]):
                    paths.add(())
                return paths
            # With no field mapping, any tainted operand can taint the whole result.
            return {()} if any(fields(arg) for arg in i.args) else set()

        values = [i for _, b in self.f.blocks for i in b if i.res is not None]
        while True:
            changed = False
            for i in values:
                new = result_fields(i)
                if new != taint.get(i.res, set()):
                    taint[i.res] = new
                    changed = True
            if not changed:
                break
        for _, b in self.f.blocks:
            if any(i.op == "store" and fields(i.args[0]) for i in b):
                raise Unsupported(f"static initialiser @{self.f.name} stores a tagged pointer")

    def kinds_fixpoint(self, k, kind_of, loaded):
        """The memory each pointer value points into, from its sources, to a fixed point. A phi or select of pointers into different memories, and a pointer
        LOADED from memory when that is "gen", is a "gen" pointer (10.INIX-721): 64 bits, a word array's byte offset tagged with its memory in the top bits (GEN_TAG),
        a buffer address untagged."""
        self.kind = k
        self.aggregate_tags = {}
        self.gen_srcs = set()
        for _ in range(4 * sum(len(b) for _, b in self.f.blocks) + 4):
            changed = False
            for _, insts in self.f.blocks:
                for i in insts:
                    if i.res is None: continue
                    r = None
                    fields = set()
                    if i.op == "alloca": r = "private"
                    elif i.op in ("getelementptr",) or (i.op in ("bitcast", "addrspacecast", "freeze") and i.ty[0] == "ptr"): r = kind_of(i.args[0])
                    elif i.op == "load" and i.ty[0] == "ptr": r = loaded
                    elif i.op == "load" and loaded == "gen": fields = pointer_paths(i.ty)
                    elif i.op == "insertvalue":
                        idx = tuple(i.extra["idx"])
                        fields = {p for p in self.tagged_fields(i.ty, i.args[0]) if p[:len(idx)] != idx}
                        fields.update(idx + p for p in self.tagged_fields(i.extra["elt"], i.args[1]))
                    elif i.op == "extractvalue":
                        agg, idx = i.extra["agg"], tuple(i.extra["idx"])
                        fields = {p[len(idx):] for p in self.tagged_fields(agg, i.args[0]) if p[:len(idx)] == idx}
                        if indexed_type(agg, idx)[0] == "ptr":
                            r = "gen" if () in fields else "addr64"
                            fields = set()
                    elif i.op == "inttoptr": r = "addr64"
                    elif i.op in ("phi", "select") and i.ty[0] == "ptr":
                        arms = i.args if i.op == "phi" else i.args[1:]
                        ks = {kind_of(a) for a in arms} - {None}
                        has_null = any(a[0] == "const" and a[2] in ("null", "zero", "undef", "poison") for a in arms)
                        if has_null and ks & set(GEN_TAG) and ks <= set(GEN_TAG) | {"addr64", "gen"}:
                            self.gen_srcs |= ks & set(GEN_TAG)
                            r = "gen"
                        else:
                            r = self.gen_merge(i.res, ks)
                    elif i.op in ("phi", "select", "freeze") and i.ty[0] in ("struct", "array"):
                        for a in i.args[1:] if i.op == "select" else i.args:
                            fields.update(self.tagged_fields(i.ty, a))
                    elif i.op == "call" and i.ty and i.ty[0] == "ptr":
                        r = "imageblock" if self.imageblock and i.extra["callee"] == "air.imageblock_data" else "addr64"
                    if r is not None and k.get(i.res) != r: k[i.res] = r; changed = True
                    if fields != self.aggregate_tags.get(i.res, set()):
                        self.aggregate_tags[i.res] = fields
                        changed = True
            if not changed: return k
        raise Unsupported("pointer kinds do not settle")

    def gen_merge(self, res, ks):
        """10.INIX-721: the kind of a phi or select of pointers of kinds KS: one kind stays itself; a buffer address with program-scope, private or threadgroup
        memory is "gen" (see kinds_fixpoint). Function-constant, payload and mesh pointers do not mix."""
        if len(ks) <= 1: return next(iter(ks), None)
        if "csmp" in ks or "smpx" in ks:   # constexpr samplers with sampler arguments
            if not ks <= {"csmp", "smpx", "addr64"}: raise Unsupported(f"pointer {res} mixes {ks}")
            return "smpx"
        if not ks <= set(GEN_TAG) | {"addr64", "gen"}: raise Unsupported(f"pointer {res} mixes {ks}")
        self.gen_srcs |= ks & set(GEN_TAG)
        return "gen"

    def gen_xor_spec(self):
        """11.INIX-950: top two bits (0..3) shared by the device's buffer addresses, XOR-ed with GEN_TAG so tags 1..3 do not collide with high-half addresses."""
        key = ("gen_xor",)
        if key not in self.s.consts:
            i = self.s.id("genxor")
            self.s.decl.append(f"{i} = OpSpecConstant {self.s.t(SU32)} 0")
            self.s.annot.append(f"OpDecorate {i} SpecId {SPEC_GEN_XOR}")
            self.s.consts[key] = i
        return self.s.consts[key]

    def to_gen(self, op, want):
        """10.INIX-721, 11.INIX-950: the value of pointer OP for a consumer of kind WANT: a word-array offset becomes a tagged 64-bit "gen" pointer when WANT is "gen"."""
        v = self.val(op); k = self.kind_of(op)
        if want == "smpx" and k == "csmp": return self.op(SU64, "OpBitwiseOr", self.op(SU64, "OpUConvert", v), self.u64(SMPX_TAG))
        if want != "gen" or k not in GEN_TAG: return v
        tag = self.op(SU32, "OpBitwiseXor", self.u32(GEN_TAG[k] >> 62), self.gen_xor_spec())
        top = self.op(SU64, "OpShiftLeftLogical", self.op(SU64, "OpUConvert", tag), self.u64(62))
        # Bit 32 keeps a zero offset distinct from null when the XOR clears the tag.
        # Dispatch reads the tag from the top two bits and the offset from the low 32 bits.
        offset = self.op(SU64, "OpBitwiseOr", self.op(SU64, "OpUConvert", v), self.u64(1 << 32))
        return self.op(SU64, "OpBitwiseOr", offset, top)

    def gen_dispatch(self, off, ty, access):
        """10.INIX-721, 11.INIX-950: ACCESS(kind, pointer) for the memory a "gen" pointer OFF points into, picked at run time from its XOR-ed tag; returns the loaded value of type TY
        (None for a store). One branch per memory the function's gen pointers can come from, the buffer address last."""
        res = self.fvar(self.sty(ty)) if ty is not None else None
        raw = self.op(SU32, "OpUConvert", self.op(SU64, "OpShiftRightLogical", off, self.u64(62)))
        tag = self.op(SU32, "OpBitwiseXor", raw, self.gen_xor_spec())
        done = self.new_block("gdone")
        for kd in sorted(self.gen_srcs) + ["addr64"]:
            if kd != "addr64":
                yes, no = self.new_block("gk"), self.new_block("gn")
                self.cur.term = ("cond", self.op(SB, "OpIEqual", tag, self.u32(GEN_TAG[kd] >> 62)), yes.name, no.name); self.cur = yes
                v = access(kd, self.op(SU32, "OpUConvert", off))
            else: v = access(kd, off)
            if res is not None: self.e(f"OpStore {res} {v}")
            self.cur.term = ("br", done.name)
            if kd != "addr64": self.cur = no
        self.cur = done
        return self.op(self.sty(ty), "OpLoad", res) if res is not None else None

    # ---- operands
    def val(self, op, t=None):
        if op[0] == "local":
            if op[1] not in self.vals: raise Unsupported(f"value %{op[1]} used before definition (unsupported order)")
            return self.vals[op[1]]
        if op[0] == "const": return self.const(op)
        if op[0] == "gep":
            _, base, src, indices = op
            kind = self.kind_of(base)
            if kind not in GEN_TAG: raise Unsupported(f"constant getelementptr on a {kind} pointer")
            return self.gep_value(base, src, indices, kind)
        if op[0] == "global":
            nm = op[1]
            if nm in self.global_off: return self.u32(self.global_off[nm])
            if nm in self.tg_off: return self.u32(self.tg_off[nm])
            if nm in self.fc: return ("fc", nm)
            if nm in self.csmp_state: return self.u32(sorted(self.csmp_state).index(nm))   # 10.INIX-721: which constexpr sampler (csmp_choice)
            raise Unsupported(f"global @{nm}")
        raise Unsupported(f"operand {op}")

    # ---------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def run(self):
        s = self.s
        self.setup_args()
        self.setup_globals()
        if self.implicit_tile_access and not self.ctors and os.environ.get("INIX_AIR_TILE_COLLECTIVES") == "workgroup":
            self.tile_collective_width = self.tile_workgroup_collectives()
        self.kinds()
        # blocks: prologue, translated blocks, exit
        self.blocks = {}
        self.order = []
        pro = self.new_block("prologue", exact=True); self.cur = pro
        self.fvars = []           # Function variable declaration lines (go first in the prologue)
        self.vals = {}
        self.phivar = {}
        rt = self.f.ret
        self.retvar = None
        if rt != llparse.VOID: self.retvar = self.fvar(self.sty(rt))
        self.local_vars()
        if self.stage == "kernel" and any(i.op == "call" and i.extra["callee"] == "air.discard_fragment"
                                          for _, insts in self.f.blocks for i in insts):
            self.discarded = self.fvar(SB, "discarded")
            self.e(f"OpStore {self.discarded} {s.c(SB, False)}")
        self.safety_setup()
        self.prologue()
        pro_end = self.cur
        exitb = self.new_block("exit")
        self.exit_name = exitb.name
        self.lower_blocks()
        guard = self.guard_cond()
        first = self.block_prefix + self.f.blocks[0][0]
        pro_end.term = ("cond", guard, first, exitb.name) if guard else ("br", first)
        self.cur = exitb
        self.report_escape()
        self.epilogue()
        cfg = structurize(self, pro.name)
        return self.finish(cfg)

    def local_vars(self):
        # allocas get offsets into one Function word array
        self.alloca_off = {}
        for _, insts in self.f.blocks:
            for i in insts:
                if i.op == "alloca":
                    if i.extra["count"] is not None and not (i.extra["count"][0] == "const" and i.extra["count"][3] == 1): raise Unsupported("dynamic alloca")
                    sz, al = size_align(i.extra["alloc"]); al = max(al, 4, i.extra["align"])
                    self.private_words = -(-self.private_words * 4 // al) * al // 4
                    self.alloca_off[i.res] = self.private_words * 4; self.private_words += -(-sz // 4)
        self.pvar = None
        if self.private_words: self.pvar = self.fvar(("array", self.private_words, SU32), "priv")
        for _, insts in self.f.blocks:
            for i in insts:
                if i.op == "phi": self.phivar[i.res] = self.fvar(self.sty(i.ty, self.kind.get(i.res)), "phi")

    def lower_blocks(self):
        phi_edges = {}
        for _, insts in self.f.blocks:
            for i in insts:
                if i.op != "phi": continue
                for v, b in zip(i.args, i.extra["blocks"]):
                    phi_edges.setdefault(b, []).append((i.res, v))
        self.phi_edges = phi_edges
        for name, insts in llvm_rpo(self.f):
            self.cur = self.new_block(self.block_prefix + name, exact=True)
            for i in insts:
                if i.op == "phi": self.vals[i.res] = self.op(self.sty(i.ty, self.kind.get(i.res)), "OpLoad", self.phivar[i.res])
            for i in insts:
                if i.op != "phi": self.inst(i, name)

    def new_block(self, hint, exact=False):
        name = hint if exact else self.s.id(hint)[1:]
        b = Block(name); self.blocks[name] = b; self.order.append(name); return b

    def fvar(self, ty, hint="fv"):
        i = self.s.id(hint); self.fvars.append(f"{i} = OpVariable {self.s.t(('ptr', 'Function', ty))} Function"); return i

    def active_invocation(self):
        return self.op(SB, "OpLogicalNot", self.op(SB, "OpLoad", self.discarded)) if self.discarded else None

    @contextmanager
    def guard_write(self, condition):
        if condition is None:
            yield
            return
        body, done = self.new_block("write"), self.new_block("write_done")
        self.cur.term = ("cond", condition, body.name, done.name)
        self.cur = body
        yield
        self.cur.term = ("br", done.name)
        self.cur = done

    # ---- entry arguments -----------------------------------------------------------------------------------------------------------------------------------------------------
    def setup_args(self):
        self.arg_kind, self.arg_info, self.fc_args = {}, {}, set()
        for idx, (t, pn) in enumerate(self.f.params):
            info = None
            for a in self.ins:
                if a and a[0][0] == "int" and a[0][1] == idx: info = a; break
            if info is None: raise Unsupported(f"argument {idx} has no AIR metadata")
            if len(info) > 2 and info[1] == ("str", "air.function_constant"):
                # [[function_constant(name)]]: the argument exists only when the constant is true. The function reads it only then, so it is bound like any other.
                self.arg_fcpred = getattr(self, "arg_fcpred", {}); self.arg_fcpred[idx] = info[2]
                info = [info[0]] + info[3:]
                self.fc_args.add(idx)
            d, tags = md_kv(info[1:])
            tag = tags[0]
            self.arg_info[idx] = (tag, d, tags, info)
            if t[0] == "ptr":
                if tag in ("air.buffer", "air.indirect_buffer"):
                    asp = d.get("air.address_space", ("int", 1))[1]
                    self.arg_kind[idx] = "threadgroup" if asp == 3 else "addr64"
                elif tag in ("air.texture", "air.sampler"): self.arg_kind[idx] = "addr64"
                elif tag == "air.payload": self.arg_kind[idx] = "payload"
                elif tag == "air.mesh": self.arg_kind[idx] = "mesh"
                elif tag == "air.mesh_grid_properties": self.arg_kind[idx] = "grid"
                elif tag == "air.patch_control_point_input" and self.patch: self.arg_kind[idx] = "cpin"
                elif tag == "air.visible_function_table": self.arg_kind[idx] = "addr64"   # 10.INIX-715: never bound here (no function pointers): null
                else: raise Unsupported(f"pointer argument {tag}")
        blocks = [idx for idx, info in self.arg_info.items() if info[0] == "air.imageblock"]
        active = [idx for idx in blocks if idx not in self.fc_args]
        if any(self.arg_info[idx][2][:2] == ["air.imageblock", "implicit"] for idx in blocks):
            if len(blocks) != 1 or not active:
                raise Unsupported("implicit tile imageblocks require one unconditional argument")
            idx = active[0]
            t, param = self.f.params[idx]
            self.setup_implicit_tile_imageblock(t, self.arg_info[idx][1], param)
            for arg_idx, kind in list(self.arg_kind.items()):
                if kind == "threadgroup":
                    _, arg_d, _, _ = self.arg_info[arg_idx]
                    loc = arg_d.get("air.location_index")
                    if not loc or loc[0] != "int" or loc[1] < 0 or loc[1] >= 8:
                        raise Unsupported(f"tile threadgroup argument slot {loc}")
                    self.arg_kind[arg_idx] = "addr64"
                    self.tile_tg_args[arg_idx] = loc[1]
        elif active:
            if len(blocks) != 1: raise Unsupported("multiple imageblock arguments")
            idx = active[0]
            t, param = self.f.params[idx]
            _, metadata, tags, _ = self.arg_info[idx]
            self.setup_imageblock(t, metadata, tags, param)

    def setup_globals(self):
        for g, ty, nm, ix in function_constants(self.m):
            self.fc[g] = (ix, nm, ty)
        for gname, g in self.m.globals.items():
            if gname in self.fc or gname.startswith("llvm.") or g["section"] == "air.fc_initializer": continue
            if gname.startswith("__air_sampler_state"):
                words = [v for _, _, v in const_scalars(g["init"], g["ty"])] if g["init"] is not None else []
                self.csmp_state[gname] = [w & 0xFFFFFFFFFFFFFFFF for w in (words + [0, 0])[:2]]; continue
            sz, al = size_align(g["ty"]); al = max(al, 4)
            if g["as"] == 3:
                self.tg_static = -(-self.tg_static // al) * al; self.tg_off[gname] = self.tg_static; self.tg_static += -(-sz // 4) * 4
            elif g["as"] in (0, 2):
                self.globals_words = -(-self.globals_words * 4 // al) * al // 4
                self.global_off[gname] = self.globals_words * 4; self.globals_words += -(-sz // 4)
            else: raise Unsupported(f"global @{gname} in address space {g['as']}")
        self.gvar = None
        if self.globals_words:
            words = [0] * self.globals_words
            for gname, off in self.global_off.items():
                init = self.m.globals[gname]["init"]
                if init is None or init[2] in ("undef", "poison", "zero", "null"): continue
                for o, t, v in const_scalars(init, self.m.globals[gname]["ty"]):
                    write_const_bytes(words, off + o, t, v)
            ids = [self.s.c(SU32, w) for w in words]
            init = self.s.composite(("array", self.globals_words, SU32), ids)
            self.gvar = self.s.var("Private", ("array", self.globals_words, SU32), "gmem", init)
        self.ctors = list(global_constructors(self.m))

    # ---- module-level interface objects ----------------------------------------------------------------------------------------------------------------------------------
    def push_constants(self):
        if self.pc is None:
            st = ("struct", (SU64, SU64, SU64, SU32, SU32, SU32, SU32), "pc")
            sid = self.s.t(st)
            self.s.annot.append(f"OpDecorate {sid} Block")
            for j, off in enumerate((0, 8, 16, 24, 28, 32, 36)): self.s.annot.append(f"OpMemberDecorate {sid} {j} Offset {off}")
            self.pc = self.s.var("PushConstant", st, "pc")
        return self.pc

    def pc_load(self, member, ty):
        p = self.op(("ptr", "PushConstant", ty), "OpAccessChain", self.push_constants(), self.u32(member))
        return self.op(ty, "OpLoad", p)

    def table_entry(self, slot, dyn=None):
        """The 64-bit table entry of a slot. DYN: the name of a program-scope global that holds the argument's index ([[texture(k)]] with k an expression of function
        constants, computed by the module's constructor), added to SLOT."""
        if not hasattr(self, "_table"): self._table = None
        if self._table is None: self._table = self.pc_load(PC_TABLE[self.stage], SU64)
        a = self.op(SU64, "OpIAdd", self._table, self.u64(8 * slot))
        if dyn is not None:
            if dyn not in self.global_off: raise Unsupported(f"argument index @{dyn} is not a program-scope global")
            k = self.mem_load("global", self.u32(self.global_off[dyn]), self.m.globals[dyn]["ty"], 4)
            if self.sty(self.m.globals[dyn]["ty"]) != SU32: raise Unsupported(f"argument index @{dyn} of type {self.m.globals[dyn]['ty']}")
            a = self.op(SU64, "OpIAdd", a, self.op(SU64, "OpIMul", self.op(SU64, "OpUConvert", k), self.u64(8)))
        return self.psb_load(a, SU64, 8)

    def used_locals(self):
        """10.INIX-715: the names of the values some instruction of the function uses."""
        if getattr(self, "_used", None) is None:
            u = self._used = set()
            def walk(x):
                if isinstance(x, tuple) and len(x) == 2 and x[0] == "local": u.add(x[1])
                elif isinstance(x, (list, tuple)):
                    for y in x: walk(y)
                elif isinstance(x, dict):
                    for y in x.values(): walk(y)
            for _, insts in self.f.blocks:
                for i in insts: walk(i.args); walk(i.extra)
        return self._used

    def arg_slot(self, d, base):
        """(table entry, slot for the reflection) of a buffer, texture or sampler argument; the slot is `-` when a function-constant expression gives it."""
        li = d["air.location_index"]
        if li[0] == "global": return self.table_entry(base, li[1]), "-"
        return self.table_entry(base + li[1]), li[1]

    def psb_load(self, addr, ty, align):
        p = self.op(("ptr", "PhysicalStorageBuffer", ty), "OpConvertUToPtr", addr)
        r = self.s.id(); self.e(f"{r} = OpLoad {self.s.t(ty)} {p} Aligned {align}"); return r

    def note_vertex_storage_write(self):
        if self.stage == "vertex" and "vertex_storage_write" not in self.refl:
            self.refl.append("vertex_storage_write")

    def psb_store(self, addr, ty, val, align):
        p = self.op(("ptr", "PhysicalStorageBuffer", ty), "OpConvertUToPtr", addr)
        self.e(f"OpStore {p} {val} Aligned {align}")

    def builtin(self, name, ty, flat=False):
        if name in self.input_vars: return self.input_vars[name]
        v = self.s.var("Input", ty, "in")
        self.s.annot.append(f"OpDecorate {v} BuiltIn {name}")
        if self.stage == "fragment" and (flat or name.startswith(("Subgroup", "NumSubgroups"))):
            self.s.annot.append(f"OpDecorate {v} Flat")
        self.input_vars[name] = v
        return v

    def wg_size(self):
        if self.wg_spec is None:
            self.s.t(SU32)
            self.s.t(("vec", 3, SU32))
            self.wg_decl = len(self.s.decl)
            self.wg_spec = ([self.s.id("wg") for _ in range(3)], self.s.id("wgs"))
        return self.wg_spec

    def tex_array(self, storage, dim="2D", arrayed=0, st=SF32, ms=0, depth=0):
        """The bindless image array of one image type. Every type aliases the same binding (0 sampled, 2 storage); the runtime's view type matches the texture's."""
        key = (storage, dim, arrayed, st) + ((ms, 1) if depth else (1,) if ms else ())
        if key not in self.tex_arr:
            img = ("image", st, dim, 2 if storage else 1, arrayed) + ((ms, 1) if depth else (1,) if ms else ())
            if dim == "1D": self.s.caps.add("Image1D" if storage else "Sampled1D")
            if dim == "Cube" and arrayed: self.s.caps.add("ImageCubeArray" if storage else "SampledCubeArray")
            if storage and self.storage_image_format:
                assert dim == "2D" and not (arrayed or ms or depth)
                img = ("formatted_image", st, self.storage_image_format)
            elif storage:
                self.s.caps |= {"StorageImageReadWithoutFormat", "StorageImageWriteWithoutFormat"}
            v = self.s.var("UniformConstant", ("rtarray", img), "texs")
            self.s.annot += [f"OpDecorate {v} DescriptorSet 0", f"OpDecorate {v} Binding {2 if storage else 0}"]
            self.s.caps |= {"RuntimeDescriptorArray", "ShaderNonUniform"}
            self.s.caps.add("StorageImageArrayNonUniformIndexing" if storage else "SampledImageArrayNonUniformIndexing")
            self.tex_arr[key] = (v, img)
        return self.tex_arr[key]

    def sampler_array(self):
        if self.smp_arr is None:
            v = self.s.var("UniformConstant", ("rtarray", ("sampler",)), "smps")
            self.s.annot += [f"OpDecorate {v} DescriptorSet 0", f"OpDecorate {v} Binding 1"]
            self.s.caps |= {"RuntimeDescriptorArray", "ShaderNonUniform", "SampledImageArrayNonUniformIndexing"}
            self.smp_arr = v
        return self.smp_arr

    def const_sampler(self, gname, compare=False, offset=0):
        """A constexpr sampler: decode the AIR state word (bit layout measured on the 4.INIX-540 corpus; fields it does not hold are refused) and load the runtime's
        sampler through a specialisation constant. Bit 63 is set in a default-constructed sampler and changes nothing (measured: fx647's fx_filt_n).
        10.INIX-714 (fx714c, one kernel per sampler, Xcode 27): address 2 repeat and 3 mirrored_repeat, mip filter 1 nearest and 2 linear, and bits 19-23
        2 * max_anisotropy - 1 (1 by default; 15 for 8, 31 for 16). Filter 2 is bicubic (fx714d), which Vulkan has only as an extension: refused.
        10.INIX-717 (fx714f): bits 16-19 are the compare function in MSL's order (1 less, 2 less_equal, 3 greater; 8 never, the default, which is why bit 19 is set in
        every other sampler), so max_anisotropy - 1 is bits 20-23. Compare functions not measured yet are refused."""
        st, hi = self.csmp_state[gname]
        if hi != 0 or st & ~0xFFFF & ~(1 << 63) & ~(0xFF << 16) != 0x7BFF0000000000:
            raise Unsupported(f"constexpr sampler state {st:#x}:{hi:#x} has fields not measured yet")
        cmpf = (st >> 16) & 15
        # Metal uses compare_func only for sample_compare and gather_compare (MSL Table 2.7).
        if compare and cmpf not in (1, 2, 3): raise Unsupported(f"constexpr sampler state {st:#x}: compare function {cmpf} not measured yet")
        addr = [(st >> k) & 7 for k in (0, 3, 6)]
        mag, mnf, mip, pixel = (st >> 9) & 3, (st >> 11) & 3, (st >> 13) & 3, (st >> 15) & 1
        aniso = ((st >> 20) & 15) + 1
        if mag == 2 and mnf == 2 and not compare and mip == 0 and addr == [1, 1, 1]:   # 10.INIX-719: bicubic (fx714d), filtered in the shader (apple_bicubic)
            self._bicubic = getattr(self, "_bicubic", set()) | {gname}; mag = mnf = 0
        if any(x > 3 for x in addr) or mag > 1 or mnf > 1 or mip > 2: raise Unsupported(f"constexpr sampler state {st:#x}: address, filter or mip field not measured yet")
        mtl_addr = [{0: 4, 1: 0, 2: 2, 3: 3}[x] for x in addr]   # AIR 0 clamp_to_zero, 1 clamp_to_edge, 2 repeat, 3 mirrored_repeat -> MTLSamplerAddressMode
        key = (mnf, mag, mip, *mtl_addr) + ((aniso, {1: 1, 2: 3, 3: 4}[cmpf]) if compare else (aniso,) if aniso > 1 else ())   # + VkCompareOp
        return self.runtime_sampler(key, offset=offset), pixel

    def runtime_sampler(self, key, offset=0):
        """The runtime's sampler for KEY (min, mag and mip filter, MTLSamplerAddressMode s, t, r[, anisotropy[, VkCompareOp]]): a `csampler` line and its specialisation constant."""
        if key not in self.csmp:
            self.csmp.append(key); self.refl.append(f"csampler {len(self.csmp) - 1} " + " ".join(map(str, key)))
        k = self.csmp.index(key)
        if not hasattr(self, "_csmp_sid"): self._csmp_sid = {}
        if k not in self._csmp_sid:
            sid = self.s.id("csmp"); self.s.decl.append(f"{sid} = OpSpecConstant {self.s.t(SU32)} 0"); self.s.annot.append(f"OpDecorate {sid} SpecId {SPEC_CSMP + k}")
            self._csmp_sid[k] = sid
        sid = self._csmp_sid[k]
        idx = self.op(SU32, "OpIAdd", sid, self.u32(offset)) if offset else sid
        arr = self.sampler_array()
        p = self.op(("ptr", "UniformConstant", ("sampler",)), "OpAccessChain", arr, idx)
        return self.op(("sampler",), "OpLoad", p)

    def nonuniform(self, i): self.s.annot.append(f"OpDecorate {i} NonUniform"); return i

    def csmp_choice(self, i):
        """10.INIX-721: a texture call whose sampler is a phi or select of constexpr samplers (`sampler s = c ? a : b;`), kind "csmp", or of constexpr samplers
        and sampler arguments, kind "smpx". A csmp value is the index of its sampler among the function's constexpr samplers (see val); an smpx value is a
        sampler argument's handle, or that index tagged with SMPX_TAG. The call is made once with each constexpr sampler the value can be (and once with the
        value as a handle, for smpx) and the result picked by the value."""
        chosen = lambda a: a[0] == "local" and self.kind.get(a[1]) in ("csmp", "smpx") and not i.extra.get("smp_handle")
        k = next((n for n, a in enumerate(i.args) if chosen(a)), None)
        if k is None: return False
        if any(chosen(a) for a in i.args[k + 1:]): raise Unsupported(f"{i.extra['callee']} with two chosen constexpr samplers")
        if i.res is None: raise Unsupported(f"{i.extra['callee']} with a chosen constexpr sampler and no result")
        mixed = self.kind[i.args[k][1]] == "smpx"
        defs, _ = self.def_use(); leaves, todo, seen = set(), [i.args[k]], set()
        while todo:   # the constexpr samplers the value can be
            a = todo.pop()
            if a[0] == "global": leaves.add(a[1]); continue
            if a[0] != "local" or a[1] in seen: continue
            seen.add(a[1]); d = defs.get(a[1])
            if mixed and self.kind.get(a[1]) == "addr64": continue    # a sampler argument (or one loaded from an argument buffer)
            if d is None or d.op not in ("phi", "select", "bitcast", "addrspacecast", "freeze"): raise Unsupported(f"constexpr sampler chosen through {d.op if d else 'an argument'}")
            todo += d.args if d.op == "phi" else d.args[1:] if d.op == "select" else d.args[:1]
        which = self.val(i.args[k]); out = None
        if mixed:   # the value as a runtime sampler first: its low 32 bits index the sampler array either way, so the unused call reads a real sampler
            self.call(llparse.Inst(f"{i.res}.smph", i.op, i.ty, i.args, dict(i.extra, smp_handle=True)))
            out = self.vals[f"{i.res}.smph"]
            tagged = self.op(SB, "OpINotEqual", self.op(SU64, "OpBitwiseAnd", which, self.u64(SMPX_TAG)), self.u64(0))
            which = self.op(SU32, "OpUConvert", which)
        for n, g in enumerate(sorted(self.csmp_state)):
            if g not in leaves: continue
            res = f"{i.res}.csmp{n}"
            self.call(llparse.Inst(res, i.op, i.ty, i.args[:k] + [("global", g)] + i.args[k + 1:], {x: y for x, y in i.extra.items() if x != "smp_handle"}))
            v = self.vals[res]
            pick = self.op(SB, "OpIEqual", which, self.u32(n))
            if mixed: pick = self.op(SB, "OpLogicalAnd", tagged, pick)
            out = v if out is None else self.op(self.sty(i.ty), "OpSelect", pick, v, out)
        self.vals[i.res] = out
        return True

    def load_image(self, handle, storage, dim="2D", arrayed=0, st=SF32, ms=0, depth=0, level=None, offset=0):
        if storage and self.stitch_storage_output is not None and handle != self.vals[self.stitch_storage_output]:
            raise Unsupported("packed stitchable textures require sampled access")
        arr, img = self.tex_array(storage, dim, arrayed, st, ms, depth)
        idx = self.op(SU32, "OpUConvert", handle)
        if level is not None: idx = self.op(SU32, "OpIAdd", idx, self.op(SU32, "OpIMul", level, self.u32(LEVEL_STRIDE)))
        if offset: idx = self.op(SU32, "OpIAdd", idx, self.u32(offset))   # 11.INIX-722: the RGBA16Uint sampled view at index + UINT_VIEW_STRIDE
        idx = self.nonuniform(idx)
        p = self.op(("ptr", "UniformConstant", img), "OpAccessChain", arr, idx); self.nonuniform(p)
        return self.nonuniform(self.op(img, "OpLoad", p)), img

    def load_sampler(self, handle, offset=0):
        arr = self.sampler_array()
        idx = self.op(SU32, "OpUConvert", handle)
        if offset: idx = self.op(SU32, "OpIAdd", idx, self.u32(offset))   # 11.INIX-722: the nearest integer-border twin at index + SMP_STRIDE
        idx = self.nonuniform(idx)
        p = self.op(("ptr", "UniformConstant", ("sampler",)), "OpAccessChain", arr, idx); self.nonuniform(p)
        return self.nonuniform(self.op(("sampler",), "OpLoad", p))

    # ---- word-array memories -----------------------------------------------------------------------------------------------------------------------------------------------
    def region(self, kind):
        if kind == "private":
            if self.pvar is None: raise Unsupported("private memory without allocas")
            return self.pvar, "Function"
        if kind == "global":
            if self.gvar is None: raise Unsupported("no program-scope globals")
            return self.gvar, "Private"
        if kind == "threadgroup": return self.tg_var(), "Workgroup"
        if kind == "imageblock": return self.imageblock_var, "Workgroup"
        if kind == "payload": return self.payload_var(), "TaskPayloadWorkgroupEXT"
        raise Unsupported(f"memory kind {kind}")

    def tg_var(self):
        if not hasattr(self, "_tg"):
            n = self.tg_words = self.s.id("tgw"); self.s.decl.append(f"{n} = OpSpecConstant {self.s.t(SU32)} {max(1, self.tg_static // 4)}"); self.s.annot.append(f"OpDecorate {n} SpecId {SPEC_TG_WORDS}")
            self._tg = self.s.var("Workgroup", ("array", n, SU32), "tg")
        return self._tg

    def payload_var(self):
        if not hasattr(self, "_pl"):
            self._pl = self.s.var("TaskPayloadWorkgroupEXT", ("array", max(1, -(-self.payload_bytes // 4)), SU32), "payload")
        return self._pl

    def word_ptr(self, kind, word_index):
        var, sc = self.region(kind)
        if self.contained() and kind in ("private", "global", "threadgroup", "imageblock"):
            n = {"private": lambda: self.u32(self.private_words), "global": lambda: self.u32(self.globals_words),
                 "threadgroup": lambda: self.tg_words, "imageblock": lambda: self.imageblock_words}[kind]()
            word_index = self.wrap_index(word_index, n)
        return self.op(("ptr", sc, SU32), "OpAccessChain", var, word_index)

    def wrap_index(self, index, length):
        self.note_escape(self.op(SB, "OpUGreaterThanEqual", index, length))
        return self.op(SU32, "OpUMod", index, length)

    def mem_load(self, kind, off, t, align):
        if kind == "gen": return self.gen_dispatch(off, t, lambda k, o: self.mem_load(k, o, t, align))
        if t[0] in ("struct", "array"):
            parts = [self.mem_load(kind, self.ptr_add(kind, off, o), et, min(align, size_align(et)[1]))
                     for o, et in member_list(t)]
            return self.op(self.sty(t), "OpCompositeConstruct", *parts)
        bs = self.bf_shape(t)
        if bs:
            st = self.sty(t); ut = ("vec", st[1], SU32) if st[0] == "vec" else SU32
            k = self.s.composite(ut, [self.u32(16)] * st[1]) if st[0] == "vec" else self.u32(16)
            return self.op(st, "OpBitcast", self.op(ut, "OpShiftLeftLogical", self.op(ut, "OpUConvert", self.mem_load(kind, off, bs, align)), k))
        if kind == "addr64":
            off = self.contain(off)
            if t == ("int", 1):
                b = self.psb_load(off, ("int", 8), 1); self.s.caps.add("StorageBuffer8BitAccess"); return self.op(SB, "OpINotEqual", b, self.s.c(("int", 8), 0))
            st = self.sty(t)
            e = t[2] if t[0] == "vec" else t; es = size_align(e)[0]
            if align and align < es and e != ("int", 8):   # under-aligned (packed quantised blocks): pieces of the alignment
                parts = [self.unaligned_load(self.op(SU64, "OpIAdd", off, self.u64(o)) if o else off, sc, align) for o, sc in scalars(t)]
                return parts[0] if t[0] != "vec" else self.op(st, "OpCompositeConstruct", *parts)
            self.psb_caps(t)
            return self.psb_load(off, st, max(1, min(align or size_align(t)[1], 16)))
        if kind == "fc": raise Unsupported("load through a function-constant pointer")
        parts = []
        for o, sc in scalars(t):
            parts.append(self.word_load(kind, off, o, sc))
        st = self.sty(t)
        if t[0] in ("int", "half", "float", "double", "ptr"): return parts[0]
        if t[0] == "vec": return self.op(st, "OpCompositeConstruct", *parts)
        raise Unsupported(f"aggregate load from {kind} memory")

    def unaligned_load(self, off, sc, align):
        n = size_align(sc)[0]; pt = ("int", 8 * align); wt = SU64 if n == 8 else SU32
        self.psb_caps(pt)
        acc = None
        for k in range(n // align):
            a = self.op(SU64, "OpIAdd", off, self.u64(k * align)) if k else off
            v = self.op(wt, "OpUConvert", self.psb_load(a, pt, align))
            if k: v = self.op(wt, "OpShiftLeftLogical", v, self.s.c(wt, 8 * align * k))
            acc = v if acc is None else self.op(wt, "OpBitwiseOr", acc, v)
        if n < 4: acc = self.op(("int", 8 * n), "OpUConvert", acc); wt = ("int", 8 * n)
        st = self.sty(sc)
        return acc if st == wt else self.op(st, "OpBitcast", acc)

    def unaligned_store(self, off, sc, v, align):
        n = size_align(sc)[0]; pt = ("int", 8 * align); wt = SU64 if n == 8 else SU32 if n == 4 else ("int", 8 * n)
        self.psb_caps(pt)
        w = v if self.sty(sc) == wt else self.op(wt, "OpBitcast", v)
        for k in range(n // align):
            a = self.op(SU64, "OpIAdd", off, self.u64(k * align)) if k else off
            x = self.op(wt, "OpShiftRightLogical", w, self.s.c(wt, 8 * align * k)) if k else w
            self.psb_store(a, pt, self.op(pt, "OpUConvert", x), align)

    @property
    def contain_mask(self):
        return CONTAIN if self._contain is None else self._contain

    def contained(self): return self.contain_mask and self.stage in SAFE_STAGES and not getattr(self, "in_ctor", False)
    def bounded(self): return self.bounds and not self.contain_mask and not getattr(self, "in_ctor", False)
    def reporting(self): return getattr(self, "escape_var", None) is not None and not getattr(self, "in_ctor", False)

    def contain(self, addr):
        """INIX_AIR_CONTAIN: keep the offset inside the window and note an address that was outside it. INIX_AIR_BOUNDS: clamp the address into the runtime's arena."""
        if self.contained():
            self.note_escape(self.op(SB, "OpINotEqual", self.op(SU64, "OpBitwiseAnd", addr, self.s.c(SU64, ~self.contain_mask)), self.window))
            return self.op(SU64, "OpBitwiseOr", self.op(SU64, "OpBitwiseAnd", addr, self.u64(self.contain_mask)), self.window)
        if not self.bounded(): return addr
        if self.reporting(): self.note_escape(self.op(SB, "OpLogicalOr", self.op(SB, "OpULessThan", addr, self.lo), self.op(SB, "OpUGreaterThan", addr, self.hi)))
        return self.ext(SU64, "UMin", [self.ext(SU64, "UMax", [addr, self.lo]), self.hi])

    def note_escape(self, moved):
        var = self.escape_var
        self.e(f"OpStore {var} {self.op(SB, 'OpLogicalOr', self.op(SB, 'OpLoad', var), moved)}")

    def safety_setup(self):
        if self.bounded(): self.lo, self.hi = self.table_entry(SLOT_LO), self.table_entry(SLOT_HI)
        if self.stage not in SAFE_STAGES or not (self.contain_mask or self.loop_limit or self.bounds == 2): return
        self.flags = self.table_entry(SLOT_FLAGS)
        if self.contain_mask or self.bounds == 2:
            self.escape_var = self.s.id("esc")
            self.fvars.append(f"{self.escape_var} = OpVariable {self.s.t(('ptr', 'Function', SB))} Function {self.s.c(SB, False)}")
        if self.contain_mask:
            self.window = self.table_entry(SLOT_WINDOW)

    def report_escape(self):
        """Word 1 of the flags: one word for all invocations, so with several invocations it may miss one. The corpus kernels run one thread."""
        if not self.reporting(): return
        a = self.op(SU64, "OpIAdd", self.flags, self.u64(4))
        old = self.op(SU32, "OpLoad", self.op(("ptr", "PhysicalStorageBuffer", SU32), "OpConvertUToPtr", a), "Aligned 4")
        self.psb_store(a, SU32, self.op(SU32, "OpSelect", self.op(SB, "OpLoad", self.escape_var), self.u32(1), old), 4)

    def psb_caps(self, t):
        e = t[2] if t[0] == "vec" else t
        if e == ("int", 8): self.s.caps.add("StorageBuffer8BitAccess")
        if e in (("int", 16), ("half",)): self.s.caps.add("StorageBuffer16BitAccess")

    def word_load(self, kind, off, o, sc):
        byte = self.op(SU32, "OpIAdd", off, self.u32(o)) if o else off
        wi = self.op(SU32, "OpShiftRightLogical", byte, self.u32(2))
        size = size_align(sc)[0]
        p = self.word_ptr(kind, wi)
        if size < 4 and kind in ("threadgroup", "imageblock"):
            # Match the relaxed Workgroup atomics used to store adjacent lanes.
            w = self.op(SU32, "OpAtomicLoad", p, self.u32(2), self.u32(0))
        else:
            w = self.op(SU32, "OpLoad", p)
        if size == 4:
            return w if sc[0] in ("int", "ptr") and self.sty(sc) == SU32 else self.op(self.sty(sc), "OpBitcast", w)
        if size == 8:
            wi2 = self.op(SU32, "OpIAdd", wi, self.u32(1))
            w2 = self.op(SU32, "OpLoad", self.word_ptr(kind, wi2))
            v2 = self.op(("vec", 2, SU32), "OpCompositeConstruct", w, w2)
            return self.op(self.sty(sc) if sc[0] != "ptr" else SU64, "OpBitcast", v2)
        sh = self.op(SU32, "OpShiftLeftLogical", self.op(SU32, "OpBitwiseAnd", byte, self.u32(3)), self.u32(3))
        x = self.op(SU32, "OpShiftRightLogical", w, sh)
        if sc == ("int", 1): return self.op(SB, "OpINotEqual", self.op(SU32, "OpBitwiseAnd", x, self.u32(0xFF)), self.u32(0))
        nt = ("int", 8 * size)
        x = self.op(nt, "OpUConvert", x)
        return x if sc[0] == "int" else self.op(self.sty(sc), "OpBitcast", x)

    def bf_shape(self, t):
        e = t[2] if t[0] == "vec" else t
        if e == ("bfloat",): return ("vec", t[1], ("int", 16)) if t[0] == "vec" else ("int", 16)
        return None

    def mem_store(self, kind, off, t, v, align):
        if kind == "gen": self.gen_dispatch(off, None, lambda k, o: self.mem_store(k, o, t, v, align)); return
        if t[0] in ("struct", "array"):
            for j, (o, et) in enumerate(member_list(t)):
                part = self.op(self.sty(et), "OpCompositeExtract", v, str(j))
                self.mem_store(kind, self.ptr_add(kind, off, o), et, part, min(align, size_align(et)[1]))
            return
        bs = self.bf_shape(t)
        if bs:
            st = self.sty(t); ut = ("vec", st[1], SU32) if st[0] == "vec" else SU32
            k = self.s.composite(ut, [self.u32(16)] * st[1]) if st[0] == "vec" else self.u32(16)
            self.mem_store(kind, off, bs, self.op(self.sty(bs), "OpUConvert", self.op(ut, "OpShiftRightLogical", self.op(ut, "OpBitcast", v), k)), align); return
        active = self.active_invocation() if kind in ("addr64", "threadgroup", "imageblock") else None
        with self.guard_write(active):
            if kind == "imageblock" and self.discarded:
                if t != self.imageblock:
                    raise Unsupported("compute discard requires whole-pixel imageblock stores")
                pixel_size, abi_align = size_align(t)
                if (align or abi_align) < pixel_size:
                    raise Unsupported("compute discard requires pixel-aligned imageblock stores")
                self.e(f"OpStore {self.imageblock_valid_at_offset(off)} {self.u32(1)}")
            self.store_scalar(kind, off, t, v, align)

    def store_scalar(self, kind, off, t, v, align):
        if kind == "addr64":
            self.note_vertex_storage_write()
            off = self.contain(off)
            if t == ("int", 1):
                self.s.caps.add("StorageBuffer8BitAccess")
                b = self.op(("int", 8), "OpSelect", v, self.s.c(("int", 8), 1), self.s.c(("int", 8), 0)); self.psb_store(off, ("int", 8), b, 1); return
            e = t[2] if t[0] == "vec" else t; es = size_align(e)[0]
            if align and align < es and e != ("int", 8):
                for j, (o, sc) in enumerate(scalars(t)):
                    part = v if t[0] != "vec" else self.op(self.sty(sc), "OpCompositeExtract", v, str(j))
                    self.unaligned_store(self.op(SU64, "OpIAdd", off, self.u64(o)) if o else off, sc, part, align)
                return
            self.psb_caps(t)
            self.psb_store(off, self.sty(t), v, max(1, min(align or size_align(t)[1], 16))); return
        sc_list = scalars(t)
        for j, (o, sc) in enumerate(sc_list):
            part = v if len(sc_list) == 1 else self.op(self.sty(sc), "OpCompositeExtract", v, str(j))
            self.word_store(kind, off, o, sc, part)

    def word_store(self, kind, off, o, sc, part):
        byte = self.op(SU32, "OpIAdd", off, self.u32(o)) if o else off
        wi = self.op(SU32, "OpShiftRightLogical", byte, self.u32(2))
        size = size_align(sc)[0]
        if size == 4:
            w = part if self.sty(sc) == SU32 else self.op(SU32, "OpBitcast", part)
            self.e(f"OpStore {self.word_ptr(kind, wi)} {w}"); return
        if size == 8:
            v2 = self.op(("vec", 2, SU32), "OpBitcast", part)
            self.e(f"OpStore {self.word_ptr(kind, wi)} {self.op(SU32, 'OpCompositeExtract', v2, '0')}")
            wi2 = self.op(SU32, "OpIAdd", wi, self.u32(1))
            self.e(f"OpStore {self.word_ptr(kind, wi2)} {self.op(SU32, 'OpCompositeExtract', v2, '1')}"); return
        if kind == "payload": raise Unsupported(f"sub-word store to {kind} memory (would race)")
        p = self.word_ptr(kind, wi)
        sh = self.op(SU32, "OpShiftLeftLogical", self.op(SU32, "OpBitwiseAnd", byte, self.u32(3)), self.u32(3))
        mask = self.u32((1 << (8 * size)) - 1)
        if sc == ("int", 1): x = self.op(SU32, "OpSelect", part, self.u32(1), self.u32(0))
        else:
            x = part if sc[0] == "int" else self.op(("int", 8 * size), "OpBitcast", part)
            x = self.op(SU32, "OpUConvert", x)
        if kind in ("threadgroup", "imageblock"):
            # Neighbours in the word may be written by other threads, and several threads may store the same value to the same field (llama.cpp fa_vec loads Q once per
            # simdgroup, 4.INIX-648): clear this field's 0 bits with one atomic AND, then set its 1 bits with one atomic OR. Both are idempotent, so duplicate stores of one
            # value agree (an XOR of old^new, as before, cancels out when two threads read the same old word).
            xs = self.op(SU32, "OpShiftLeftLogical", x, sh)
            keep = self.op(SU32, "OpBitwiseOr", self.op(SU32, "OpNot", self.op(SU32, "OpShiftLeftLogical", mask, sh)), xs)
            self.op(SU32, "OpAtomicAnd", p, self.u32(2), self.u32(0), keep)
            self.op(SU32, "OpAtomicOr", p, self.u32(2), self.u32(0), xs); return
        w = self.op(SU32, "OpLoad", p)
        clr = self.op(SU32, "OpNot", self.op(SU32, "OpShiftLeftLogical", mask, sh))
        nw = self.op(SU32, "OpBitwiseOr", self.op(SU32, "OpBitwiseAnd", w, clr), self.op(SU32, "OpShiftLeftLogical", x, sh))
        self.e(f"OpStore {p} {nw}")

    # ---- prologue: argument values ------------------------------------------------------------------------------------------------------------------------------------------
    def prologue(self):
        s = self.s
        for fn in self.ctors:
            fid = self.ctor_function(fn)
            self.op(("void",), "OpFunctionCall", fid)
        if self.imageblock: self.allocate_imageblock()
        if self.implicit_tile_access: self.allocate_implicit_tile_imageblock()
        self.payload_bytes = 0
        for idx, (tag, d, tags, info) in self.arg_info.items():
            if tag == "air.payload": self.payload_bytes = d["air.arg_type_size"][1]
        if self.stage == "mesh": self.mesh_setup()
        if self.stage == "object": self.object_setup()
        for idx, (t, pn) in enumerate(self.f.params):
            tag, d, tags, info = self.arg_info[idx]
            v = None
            if tag in ("air.buffer", "air.indirect_buffer"):
                slot = d["air.location_index"][1]
                if idx in self.tile_tg_args:
                    slot = self.tile_tg_args[idx]
                    v = self.op(SU64, "OpIAdd", self.tile_tg_base(), self.table_entry(SLOT_TILE_TGMEM_OFF + slot))
                    self.refl.append(f"tgarg {slot}")
                elif self.arg_kind[idx] == "threadgroup":
                    v = s.id("tgbase"); s.decl.append(f"{v} = OpSpecConstant {s.t(SU32)} {self.tg_static}"); s.annot.append(f"OpDecorate {v} SpecId {SPEC_TG_BASE + slot}")
                    self.refl.append(f"tgarg {slot}")
                else:
                    v, slot = self.arg_slot(d, 0)
                    if slot != "-": self.refl.append(f"buffer {slot} {d.get('air.buffer_size', d.get('air.arg_type_size', ('int', 0)))[1]} {d.get('air.arg_name', ('str', '-'))[1]}")
                    # 10.INIX-715: a buffer the function need not be given: under a function constant, or never read (Metal's inactive argument)
                    if slot != "-" and (idx in self.fc_args or pn not in self.used_locals()): self.refl.append(f"optbuffer {slot}")
                    if slot != "-" and ("air.read_write" in tags or "air.write" in tags): self.refl.append(f"bufwrite {slot}")   # 10.INIX-721: the runtime refuses an unbound argument that may be written
                    if slot != "-" and "air.struct_type_info" in d: self.refl.extend(struct_members(self.m, slot, d["air.struct_type_info"]))
            elif tag in ("air.texture", "air.sampler") and t == ("ptr", 0) and d.get("air.arg_type_name", ("str", ""))[1].startswith("array<"):
                # mo-4zvmmv: array<texture, N> or array<sampler, N>: a pointer to N handles passed by value, which are the N table entries from the first slot
                if d["air.location_index"][0] != "int": raise Unsupported("array argument at an index given by a function constant")
                slot = d["air.location_index"][1]
                if not hasattr(self, "_table") or self._table is None: self._table = self.pc_load(PC_TABLE[self.stage], SU64)
                v = self.op(SU64, "OpIAdd", self._table, self.u64(8 * (slot + (SLOT_TEX if tag == "air.texture" else SLOT_SMP))))
                name = d.get("air.arg_name", ("str", "-"))[1]
                if tag == "air.texture":
                    acc = "write" if "air.write" in tags else "read_write" if "air.read_write" in tags else "sample" if "air.sample" in tags else "read"
                    self.refl.append(f"texture {slot} {acc} {d['air.arg_type_name'][1].replace(' ', '')} {name}")
                else: self.refl.append(f"sampler {slot} {name}")
            elif tag in ("air.texture", "air.buffer") and t == ("ptr", 0) and d.get("air.arg_type_name", ("str", ""))[1].startswith("array_ref<"):
                # array_ref<texture> or array_ref<device void *>: a pointer to consecutive table entries from the first slot (the count comes from a function constant)
                if d["air.location_index"][0] != "int": raise Unsupported("array_ref argument at an index given by a function constant")
                slot = d["air.location_index"][1] + (SLOT_TEX if tag == "air.texture" else 0)
                if not hasattr(self, "_table") or self._table is None: self._table = self.pc_load(PC_TABLE[self.stage], SU64)
                v = self.op(SU64, "OpIAdd", self._table, self.u64(8 * slot))
                self.refl.append(f"{'texture' if tag == 'air.texture' else 'buffer'}array {d['air.location_index'][1]} {d.get('air.arg_name', ('str', '-'))[1]}")
            elif tag == "air.texture":
                v, slot = self.arg_slot(d, SLOT_TEX)
                acc = "write" if "air.write" in tags else "read_write" if "air.read_write" in tags else "sample" if "air.sample" in tags else "read"
                if slot != "-": self.refl.append(f"texture {slot} {acc} {d.get('air.arg_type_name', ('str', '-'))[1].replace(' ', '')} {d.get('air.arg_name', ('str', '-'))[1]}")
                self.tex_access = getattr(self, "tex_access", {}); self.tex_access[pn] = acc
            elif tag == "air.visible_function_table":
                slot = self.visible_tables.get(pn)
                v = self.table_entry(slot) if slot is not None else self.u64(0)
                if slot is not None:
                    self.refl.append(f"visible_table {slot}")
                    if idx in self.fc_args:
                        self.reflect_visible_table_predicate(slot, self.arg_fcpred[idx])
            elif tag == "air.sampler":
                v, slot = self.arg_slot(d, SLOT_SMP)
                if slot != "-": self.refl.append(f"sampler {slot} {d.get('air.arg_name', ('str', '-'))[1]}")
            elif tag in BUILTIN_IN:
                bname, width, flat = BUILTIN_IN[tag]
                v = self.builtin_value(tag, bname, width, t, flat)
            elif tag == "air.fragment_input":
                v = self.fragment_input(t, d, tags, info)
            elif tag == "air.vertex_input":
                var = s.var("Input", self.sty(t), "va"); s.annot.append(f"OpDecorate {var} Location {d['air.location_index'][1]}")
                v = self.op(self.sty(t), "OpLoad", var)
            elif tag == "air.render_target":
                v = self.render_target_input(t, info)
            elif tag == "air.patch_control_point_input":
                v = self.control_point_input(info)
            elif tag in ("air.mesh", "air.mesh_grid_properties"): v = s.null(SU32)
            elif tag == "air.payload": v = self.u32(0)
            elif tag == "air.threads_per_threadgroup":
                v = self.vec_like(self.wg_size()[1], t)
            elif tag == "air.quadgroup_index_in_threadgroup" and self.implicit_tile_access:
                v = self.tile_quad_index(t)
            elif tag == "air.sample_mask_in":   # SampleMask is an array of words; Metal's is the first
                if self.stage != "fragment": raise Unsupported("sample_mask_in outside a fragment function")
                var = self.builtin("SampleMask", ("array", 1, SU32), True)
                v = self.op(SU32, "OpLoad", self.op(("ptr", "Input", SU32), "OpAccessChain", var, self.u32(0)))
                if self.sty(t) != SU32: v = self.op(self.sty(t), "OpUConvert", v)
            elif tag == "air.barycentric_coord":
                # 10.INIX-717: SPV_KHR_fragment_shader_barycentric; component k weighs the primitive's vertex k, as Metal's does
                if self.stage != "fragment": raise Unsupported("barycentric_coord outside a fragment function")
                s.caps.add("FragmentBarycentricKHR"); s.exts.add("SPV_KHR_fragment_shader_barycentric")
                bn = "BaryCoordNoPerspKHR" if "air.no_perspective" in tags else "BaryCoordKHR"
                key = bn + (".centroid" if "air.centroid" in tags else ".sample" if "air.sample" in tags else "")
                if key not in self.input_vars:
                    var = s.var("Input", ("vec", 3, SF32), "bary"); s.annot.append(f"OpDecorate {var} BuiltIn {bn}")
                    if "air.centroid" in tags: s.annot.append(f"OpDecorate {var} Centroid")
                    if "air.sample" in tags: s.caps.add("SampleRateShading"); s.annot.append(f"OpDecorate {var} Sample")
                    self.input_vars[key] = var
                v = self.op(("vec", 3, SF32), "OpLoad", self.input_vars[key]); st = self.sty(t)
                if st == SF32: v = self.op(SF32, "OpCompositeExtract", v, "0")
                elif st == ("vec", 2, SF32): v = self.op(st, "OpVectorShuffle", v, v, "0", "1")
                elif st != ("vec", 3, SF32): raise Unsupported(f"barycentric_coord of type {t}")
                self.refl.append("barycentric")
            elif tag == "air.amplification_count":
                v = self.s.c(self.sty(t), 1); self.refl.append("amplification")
            elif tag == "air.threads_per_grid":
                gs = [self.pc_load(3 + j, SU32) for j in range(3)]; self.refl.append("gridsize")   # 10.INIX-717: the runtime refuses it in an indirect dispatch
                v = self.vec_like(self.op(("vec", 3, SU32), "OpCompositeConstruct", *gs), t)
            elif tag == "air.imageblock": v = self.imageblock_arg(idx, t)
            else: raise Unsupported(f"argument kind {tag}")
            self.vals[pn] = v
        if self.stage == "kernel": self.wg_size()

    def visible_table_error(self, table):
        pt = ("ptr", "PhysicalStorageBuffer", SU32)
        ptr = self.op(pt, "OpConvertUToPtr", table)
        self.op(SU32, "OpAtomicOr", ptr, self.u32(1), self.u32(0x48), self.u32(1))

    def reflect_visible_table_predicate(self, slot, ref):
        # Only make the binding optional if the host can prove the predicate false.
        # LLVM can drop metadata-only globals. Runtime values also require a binding.
        node = md_list(self.m, ref)
        if not node or node[0][0] != "global":
            return
        pred = node[0][1]
        if pred in self.fc and self.fc[pred][2] == "bool":
            self.fc_value(pred, None)
            self.refl.append(f"visible_table_fc {slot} {self.fc[pred][0]} 0 {0xFFFFFFFF}")
            return
        if pred not in self.global_off or self.m.globals[pred]["ty"] not in (("int", 1), ("int", 8)):
            return
        store = self.fc_selector_store(pred)
        if store is None or len(store[0]) != 1:
            return

        # Trace the bits that can make the constructor's stored byte nonzero.
        blocks, value = store
        defs = {i.res: i for i in blocks[0][1] if i.res is not None}
        mask = (1 << self.m.globals[pred]["ty"][1]) - 1
        lane = None
        guard = None
        while value[0] == "local" and value[1] in defs:
            i = defs[value[1]]
            if i.op == "load" and i.args[0][0] == "global" and not i.extra.get("ptr_cast"):
                g = i.args[0][1]
                if g in self.global_off:
                    # mo-4zvmmv: a program-scope constant that this constructor set before the load, and nothing else sets
                    kept, body = self.fc_selector_store(g), blocks[0][1]
                    if kept is None or not any(s.op == "store" and s.args[1] == i.args[0] and s.ty == i.ty for s in body[:body.index(i)]):
                        return
                    value = kept[1]
                    continue
                if g not in self.fc or (guard is not None and guard != g):
                    return
                ix, _, ty = self.fc[g]
                if lane is not None:
                    if ty != "uint4" or i.ty != ("vec", 4, SU32):
                        return
                elif ty == "bool":
                    mask = 0xFFFFFFFF if mask & 1 else 0
                elif ty not in ("char", "uchar", "short", "ushort", "int", "uint"):
                    return
                self.fc_value(g, None)
                if guard is None:
                    self.refl.append(f"visible_table_fc {slot} {ix} {lane or 0} {mask}")
                else:
                    self.refl.append(f"visible_table_fc_default {slot} {ix} {lane or 0} {mask} {default_on}")
                return
            if i.op == "extractelement" and i.ty == SU32 and lane is None:
                index = i.args[1]
                if index[0] != "const" or index[2] != "int" or not 0 <= index[3] < 4:
                    return
                lane = index[3]
            elif lane is not None:
                return
            elif i.op == "select" and guard is None and i.ty[0] == "int":
                condition, when_defined, fallback = i.args
                guard = self.fc_defined_global(defs, condition)
                if guard is None or fallback[:2] != ("const", i.ty) or fallback[2] not in ("int", "bool"):
                    return
                default_on = int(bool(mask & fallback[3]))
                value = when_defined
                continue
            elif i.op in ("trunc", "zext") and i.extra["src"][0] == "int":
                mask &= (1 << i.extra["src"][1]) - 1
            elif (i.op == "call" and i.extra["callee"].startswith("air.normalize_function_constant_predicate.")
                    and i.extra["argty"] == [i.ty] and i.ty[0] == "int"):
                mask = (1 << i.ty[1]) - 1 if mask & 1 else 0
            elif i.op == "icmp" and i.extra["pred"] == "ne" and i.extra["src"][0] == "int" and i.args[1] == ("const", i.extra["src"], "int", 0):
                mask = (1 << i.extra["src"][1]) - 1 if mask & 1 else 0
            elif i.op in ("and", "lshr") and i.args[1][:3] == ("const", i.ty, "int"):
                literal = i.args[1][3]
                if i.op == "and":
                    mask &= literal
                elif 0 <= literal < i.ty[1]:
                    mask = (mask << literal) & ((1 << i.ty[1]) - 1)
                else:
                    return
            else:
                return
            value = i.args[0]

    def control_point_input(self, info):
        """The patch's control points: one input array per [[attribute]] of the control-point struct, indexed by ControlPoint(i) (see the call). The attributes come in the
        order of the struct's members, after the entry that names the control-point function."""
        s = self.s; fname = None; locs = []
        for item in info[2:]:
            node = md_list(self.m, item) if item[0] in ("ref", "tuple") else [item]
            d = {node[j][1]: node[j + 1] for j in range(len(node) - 1) if node[j][0] == "str"}
            if "air.patch_control_point_function" in d: fname = d["air.patch_control_point_function"][1]
            if "air.location_index" in d: locs.append(d["air.location_index"][1])
        if fname is None or not locs: raise Unsupported("patch control points without a control-point function or attributes")
        self.cp_fn, self.cp_locs, self.cp_vars = fname, locs, None
        return self.u32(0)

    def control_point(self, i):
        """ControlPoint(index, input): the control point's attributes, from the input arrays (declared on first use, when the member types are known)."""
        rt = self.sty(i.ty); n = self.patch[1]
        members = list(rt[1]) if rt[0] == "struct" else [rt]
        if self.cp_vars is None:
            if len(members) != len(self.cp_locs): raise Unsupported("control-point struct does not match its attributes")
            self.cp_vars = []
            for mt, loc in zip(members, self.cp_locs):
                var = self.s.var("Input", ("array", n, mt), "cp"); self.s.annot.append(f"OpDecorate {var} Location {loc}"); self.cp_vars.append(var)
            self.cp_types = members
        idx = self.val(i.args[0])
        parts = [self.op(mt, "OpLoad", self.op(("ptr", "Input", mt), "OpAccessChain", var, idx)) for mt, var in zip(members, self.cp_vars)]
        self.vals[i.res] = self.op(rt, "OpCompositeConstruct", *parts) if rt[0] == "struct" else parts[0]

    def vec_like(self, v3, t):
        if t[0] == "vec" and t[1] == 3: r = v3
        elif t[0] == "vec": r = self.op(("vec", t[1], SU32), "OpVectorShuffle", v3, v3, *[str(j) for j in range(t[1])])
        else: r = self.op(SU32, "OpCompositeExtract", v3, "0")
        et = t[2] if t[0] == "vec" else t
        if et == ("int", 16): r = self.op(self.sty(t), "OpUConvert", r)
        return r

    def builtin_value(self, tag, bname, width, t, flat):
        if bname == "TessCoord":       # float3 for a triangle patch, float2 for a quad
            self.s.caps.add("Tessellation")
            v = self.op(("vec", 3, SF32), "OpLoad", self.builtin(bname, ("vec", 3, SF32)))
            return v if self.sty(t) == ("vec", 3, SF32) else self.op(self.sty(t), "OpVectorShuffle", v, v, "0", "1")
        ty = ("vec", 3, SU32) if width == 3 else SB if bname == "FrontFacing" else ("vec", 4, SF32) if bname == "FragCoord" else ("vec", 2, SF32) if bname == "PointCoord" else SU32
        subgroup = bname in ("SubgroupLocalInvocationId", "SubgroupSize", "SubgroupId", "NumSubgroups")
        if self.tile_collective_width and subgroup:
            v = self.tile_subgroup_value(bname)
            return self.op(self.sty(t), "OpUConvert", v) if t == I16 else v
        if subgroup: self.s.caps.add("GroupNonUniform")
        if self.implicit_tile_access and tag != "air.thread_index_in_quadgroup":
            self.implicit_tile_subgroup32 |= bname in ("SubgroupLocalInvocationId", "SubgroupSize", "SubgroupId", "NumSubgroups")
        if bname == "Layer" and self.implicit_tile_access:
            layer = self.pc_load(6, SU32)
            active = self.op(SB, "OpINotEqual", layer, self.u32(0))
            v = self.op(SU32, "OpSelect", active, self.op(SU32, "OpISub", layer, self.u32(1)), self.u32(0))
            return self.op(("int", 16), "OpUConvert", v) if t == ("int", 16) else v
        if bname in BUILTIN_CAP: self.s.caps.add(BUILTIN_CAP[bname])
        if bname == "PrimitiveId" and self.stage == "fragment": self.s.caps.add("Geometry")
        if bname == "ViewIndex": self.refl.append("amplification")   # the runtime runs these with an amplification count of 1 only
        var = self.builtin(bname, ty, flat)
        v = self.op(ty, "OpLoad", var)
        if bname == "Layer" and self.stage == "fragment":
            layer = self.pc_load(6, SU32)
            active = self.op(SB, "OpINotEqual", layer, self.u32(0))
            v = self.op(SU32, "OpSelect", active, self.op(SU32, "OpISub", layer, self.u32(1)), v)
        if tag == "air.thread_index_in_quadgroup": v = self.op(SU32, "OpBitwiseAnd", v, self.u32(3))
        if width == 3: return self.vec_like(v, t)
        if bname in ("FrontFacing", "PointCoord"): return v
        if bname == "FragCoord": return v if t == ("vec", 4, ("float",)) else self.op(self.sty(t), "OpVectorShuffle", v, v, *[str(j) for j in range(t[1])])
        if bname == "PrimitiveId" and self.patch:   # patch_id counts from the draw's patchStart, which the runtime keeps in the vertex table
            v = self.op(SU32, "OpIAdd", v, self.op(SU32, "OpUConvert", self.table_entry(SLOT_TESSP)))
        if t == ("int", 16): return self.op(("int", 16), "OpUConvert", v)
        return v

    def render_target_input(self, t, info):
        """Programmable blending: the attachment's value at this pixel. The runtime copies the attachment to the texture in table slot SLOT_RTREAD before the draw, when the
        fragment function declares SPEC_RTREAD; a draw that covers a pixel twice therefore reads the value from before the draw."""
        if info[2][0] != "int" or info[2][1] != 0: return self.render_target_input_any(t, info)
        s = self.s
        if not hasattr(self, "_rtread"):
            i = s.id("rtread"); s.decl.append(f"{i} = OpSpecConstant {s.t(SU32)} 0"); s.annot.append(f"OpDecorate {i} SpecId {SPEC_RTREAD}"); self._rtread = i
        fc = self.op(("vec", 4, SF32), "OpLoad", self.builtin("FragCoord", ("vec", 4, SF32)))
        xy = self.op(("vec", 2, SU32), "OpConvertFToU", self.op(("vec", 2, SF32), "OpVectorShuffle", fc, fc, "0", "1"))
        img, _ = self.load_image(self.table_entry(SLOT_RTREAD), False, "2D", 0, SF32)
        r = self.op(("vec", 4, SF32), "OpImageFetch", img, xy, "Lod", self.u32(0))
        return self.attachment_value(r, t)

    def fragment_input(self, t, d, tags, info):
        name = d["air.fragment_input"][1] if d.get("air.fragment_input", ("",))[0] == "str" else None
        st = self.sty(t); wt = vary32(st)
        v = self.s.var("Input", wt, "vin")
        self._in_loc = getattr(self, "_in_loc", -1) + 1   # placeholder, distinct for spirv-val; the runtime rewrites it to the matching vertex output
        self.s.annot.append(f"OpDecorate {v} Location {self._in_loc}")
        if "air.flat" in tags or st[0] == "int" or (st[0] == "vec" and st[2][0] == "int"): self.s.annot.append(f"OpDecorate {v} Flat")
        if "air.no_perspective" in tags: self.s.annot.append(f"OpDecorate {v} NoPerspective")
        if "air.centroid" in tags: self.s.annot.append(f"OpDecorate {v} Centroid")
        if "air.sample" in tags: self.s.annot.append(f"OpDecorate {v} Sample"); self.s.caps.add("SampleRateShading")
        self.s.names.append(f'OpName {v} "inix.in.{name}"')
        self.varyings.append(("in", name, v))
        r = self.op(wt, "OpLoad", v)
        return r if wt == st else self.op(st, vary_convert(st), r)

    def guard_cond(self):
        """dispatchThreads with a partial last threadgroup: threads outside the grid return at once (kernels without barriers or derivatives only)."""
        if self.stage != "kernel" or self.has_barrier() or self.compute_derivatives: return None
        self.cur = self.blocks["prologue"]
        gid = self.op(("vec", 3, SU32), "OpLoad", self.builtin("GlobalInvocationId", ("vec", 3, SU32)))
        grid = self.op(("vec", 3, SU32), "OpCompositeConstruct", *[self.pc_load(3 + j, SU32) for j in range(3)])
        lt = self.op(("vec", 3, SB), "OpULessThan", gid, grid)
        return self.op(SB, "OpAll", lt)

    def require_derivatives(self, operation):
        if getattr(self, "in_ctor", False) or self.stage not in ("kernel", "fragment"):
            raise Unsupported(f"{operation} requires a fragment or compute entry point")
        if self.stage == "kernel":
            self.compute_derivatives = True

    def has_barrier(self):
        return bool(self.discarded and self.imageblock) or any(
            i.op == "call" and i.extra["callee"].startswith(("air.wg.barrier", "air.simdgroup.barrier"))
            for _, b in self.f.blocks for i in b)

    def ctor_function(self, fname):
        """Translate a static initialiser in its own function with the same program-scope globals."""
        f = self.m.funcs.get(fname)
        if f is None or f.params or f.ret != llparse.VOID:
            raise Unsupported(f"static initialiser {fname} must be a defined void function with no arguments")
        fid = self.s.id("ctor")
        ctor = copy(self)
        ctor.f, ctor.in_ctor, ctor.discarded = fold_aggregate_extracts(f), True, None
        ctor.block_prefix = fid[1:] + "_B"
        ctor.blocks, ctor.order, ctor.fvars = {}, [], []
        ctor.vals, ctor.phivar, ctor.private_words = {}, {}, 0
        ctor.kinds()
        ctor.check_ctor_stores()
        prologue = ctor.new_block("ctor_entry")
        exitb = ctor.new_block("ctor_exit")
        ctor.exit_name = exitb.name
        prologue.term = ("br", ctor.block_prefix + f.blocks[0][0])
        exitb.term = ("raw", "OpReturn")
        ctor.local_vars()
        ctor.lower_blocks()
        cfg = structurize(ctor, prologue.name)
        self.s.func_text_ctor = getattr(self.s, "func_text_ctor", [])
        self.s.func_text_ctor += ctor.function_text(fid, cfg)
        self.ctor_gen_srcs.update(ctor.gen_srcs)
        return fid

    # ---- instructions -----------------------------------------------------------------------------------------------------------------------------------------------------
    def inst(self, i, bname):
        self.inst1(i, bname)
        t = i.ty
        if t and (t[2] if t[0] == "vec" else t) == ("bfloat",) and i.op in BF_ROUNDED: self.vals[i.res] = self.bf_round(self.sty(t), self.vals[i.res])

    def bf_round(self, st, x):
        """float to bfloat in a float register: keep the top 16 bits, round to nearest even (the addend carries into the exponent as it should)."""
        def k(v): return self.s.composite(("vec", st[1], SU32), [self.u32(v)] * st[1]) if st[0] == "vec" else self.u32(v)
        ut = ("vec", st[1], SU32) if st[0] == "vec" else SU32
        u = self.op(ut, "OpBitcast", x)
        odd = self.op(ut, "OpBitwiseAnd", self.op(ut, "OpShiftRightLogical", u, k(16)), k(1))
        r = self.op(ut, "OpBitwiseAnd", self.op(ut, "OpIAdd", u, self.op(ut, "OpIAdd", k(0x7FFF), odd)), k(0xFFFF0000))
        nan = self.op(("vec", st[1], SB) if st[0] == "vec" else SB, "OpIsNan", x)
        return self.op(st, "OpSelect", nan, x, self.op(st, "OpBitcast", r))

    def inst1(self, i, bname):
        op = i.op
        if op in BIN:
            a, b = self.val(i.args[0]), self.val(i.args[1])
            st = self.sty(i.ty)
            et = st[2] if st[0] == "vec" else st
            if et == SB:
                name = {"and": "OpLogicalAnd", "or": "OpLogicalOr", "xor": "OpLogicalNotEqual"}.get(op)
                if not name: raise Unsupported(f"{op} on i1")
                self.vals[i.res] = self.op(st, name, a, b); return
            if op in NARROW_SUNK and et == ("float", 16):
                r = self.narrow_after(i, st)
                if r: self.vals[i.res] = r; return
            if op in ("fadd", "fsub") and CONTRACT == "fuse" and (i.ty[2] if i.ty[0] == "vec" else i.ty) != ("bfloat",):
                r = self.fuse(i, st)
                if r: self.vals[i.res] = r; return
            if op == "fdiv" and et == SF32 and DIV == "wide" and {"fast", "arcp"} & set(i.extra.get("flags", [])):
                self.vals[i.res] = self.apple_scalar(st, self.apple_div, a, b); return   # Apple's fast divide: x * its reciprocal (4.INIX-646)
            if op == "fdiv" and (et == ("float", 16) or (et == ("float", 32) and DIV == "wide")):
                # Apple GPUs divide halves exactly (measured: equal to a float divide rounded to half); some Vulkan drivers use a half reciprocal. Floats: Apple's fast
                # divide was within 1 ULP of the exact quotient but its rounding is not reproduced; dividing in double keeps Linux at the exact quotient, so within 1 ULP of it.
                wt = ("float", et[1] * 2)
                wst = ("vec", st[1], wt) if st[0] == "vec" else wt
                q = self.op(wst, "OpFDiv", self.op(wst, "OpFConvert", a), self.op(wst, "OpFConvert", b))
                if et == ("float", 16):   # a NaN quotient as Apple's one half NaN 0x7E00, whatever the operands' payloads (fx_h16_fn 1.0h / x)
                    qn = self.s.c(wt, float("nan")); bt = ("vec", st[1], SB) if st[0] == "vec" else SB
                    q = self.op(wst, "OpSelect", self.op(bt, "OpIsNan", q), self.s.composite(wst, [qn] * st[1]) if st[0] == "vec" else qn, q)
                self.vals[i.res] = self.op(st, "OpFConvert", q); return
            r = self.op(st, BIN[op], a, b)
            if et[0] == "float" and CONTRACT != "device": self.s.annot.append(f"OpDecorate {r} NoContraction")
            self.vals[i.res] = r; return
        if op == "fneg": self.vals[i.res] = self.op(self.sty(i.ty), "OpFNegate", self.val(i.args[0])); return
        if op == "icmp":
            src = i.extra["src"]
            pred = i.extra["pred"]
            et = src[2] if src[0] == "vec" else src
            if et == ("int", 1):
                name = {"eq": "OpLogicalEqual", "ne": "OpLogicalNotEqual"}.get(pred)
                if not name: raise Unsupported(f"icmp {pred} on i1")
            else: name = ICMP[pred]
            operands = map(self.val, i.args)
            if et[0] == "ptr":
                kinds = {self.kind_of(a) for a in i.args}
                if len(kinds) > 1 and kinds <= GEN_TAG.keys() | {"addr64", "gen", None}:
                    # Tag word-array offsets so offset zero remains distinct from null.
                    self.gen_comparison_srcs.update(kinds & GEN_TAG.keys())
                    operands = (self.to_gen(a, "gen") for a in i.args)
            self.vals[i.res] = self.op(self.sty(i.ty), name, *operands); return
        if op == "fcmp":
            pred = i.extra["pred"]
            if pred in ("true", "false"): self.vals[i.res] = self.s.c(SB, pred == "true") if i.ty[0] != "vec" else self.s.composite(self.sty(i.ty), [self.s.c(SB, pred == "true")] * i.ty[1]); return
            a, b = self.val(i.args[0]), self.val(i.args[1])
            if pred == "ord": r = self.op(self.sty(i.ty), "OpLogicalNot", self.op(self.sty(i.ty), "OpLogicalOr", self.op(self.sty(i.ty), "OpIsNan", a), self.op(self.sty(i.ty), "OpIsNan", b)))
            elif pred == "uno": r = self.op(self.sty(i.ty), "OpLogicalOr", self.op(self.sty(i.ty), "OpIsNan", a), self.op(self.sty(i.ty), "OpIsNan", b))
            else: r = self.op(self.sty(i.ty), FCMP[pred], a, b)
            self.vals[i.res] = r; return
        if op == "select":
            kind = self.kind.get(i.res)
            rt = self.sty(i.ty, kind)
            c = self.val(i.args[0])
            a, b = (self.s.null(rt) if x[0] == "const" and x[2] in ("null", "zero", "undef", "poison") and i.ty[0] == "ptr" else self.to_gen(x, kind) for x in i.args[1:])
            self.vals[i.res] = self.op(rt, "OpSelect", c, a, b); return
        if op in CASTS_: self.cast(i); return
        if op == "freeze": self.vals[i.res] = self.val(i.args[0]); return
        if op == "alloca": self.vals[i.res] = self.u32(self.alloca_off[i.res]); return
        if op == "getelementptr": self.gep(i); return
        if op == "load":
            p = i.args[0]; kind = self.kind_of(p)
            if p[0] == "global" and p[1] in self.fc:
                self.vals[i.res] = self.fc_value(p[1], i.ty); return
            if kind is None: raise Unsupported(f"load through a pointer of unknown kind ({p})")
            self.vals[i.res] = self.mem_load(kind, self.val(p), i.ty, i.extra["align"]); return
        if op == "store":
            p = i.args[1]; kind = self.kind_of(p)
            if p[0] == "global" and p[1] in self.fc: raise Unsupported("store to a function constant")
            if kind is None: raise Unsupported("store through a pointer of unknown kind")
            if self.imageblock and i.ty[0] == "ptr" and self.kind_of(i.args[0]) == "imageblock":
                raise Unsupported("storing an imageblock_data pointer")
            # A pointer to private, program-scope or threadgroup memory stored into memory (10.INIX-717: CoreRE passes a struct that way to a linked [[visible]]
            # function, whose call is undefined here) is kept as a tagged "gen" pointer (10.INIX-721), so a load of it in this function finds its memory again
            v = self.to_gen(i.args[0], "gen") if i.ty[0] == "ptr" else self.val(i.args[0])
            self.mem_store(kind, self.val(p), i.ty, v, i.extra["align"]); return
        if op == "extractvalue":
            source = i.args[0]
            if source[0] == "local" and source[1] in self.texel_only:
                self.vals[i.res] = self.val(source)
                return
            t = indexed_type(i.extra["agg"], i.extra["idx"])
            self.vals[i.res] = self.op(self.sty(t), "OpCompositeExtract", self.val(i.args[0]), *[str(x) for x in i.extra["idx"]]); return
        if op == "insertvalue":
            field = self.aggregate_value(i.extra["elt"], i.args[1])
            self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeInsert", field, self.val(i.args[0]), *[str(x) for x in i.extra["idx"]]); return
        if op in ("extractelement", "insertelement", "shufflevector") and (self.is_mat(i.ty) or self.is_mat(i.extra.get("vec")) or self.is_mat(i.extra.get("src"))):
            self.mat_vector_op(i); return
        if op == "extractelement":
            idx = i.args[1]
            if idx[0] == "const" and idx[2] in ("int", "bool"): self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeExtract", self.val(i.args[0]), str(int(idx[3])))
            else: self.vals[i.res] = self.op(self.sty(i.ty), "OpVectorExtractDynamic", self.val(i.args[0]), self.vector_index(idx, i.extra["idxty"]))
            return
        if op == "insertelement":
            idx = i.args[2]
            elem = self.aggregate_value(i.ty[2], i.args[1])
            if idx[0] == "const" and idx[2] in ("int", "bool"): self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeInsert", elem, self.val(i.args[0]), str(int(idx[3])))
            else: self.vals[i.res] = self.op(self.sty(i.ty), "OpVectorInsertDynamic", self.val(i.args[0]), elem, self.vector_index(idx, i.extra["idxty"]))
            return
        if op == "shufflevector":
            a, b = self.val(i.args[0]), self.val(i.args[1])
            lanes = [str(x) if x >= 0 else "0xFFFFFFFF" for x in i.extra["mask"]]
            if i.ty[1] > 4: raise Unsupported("wide shuffle")
            if i.ty[1] == 1: raise Unsupported("one-lane vector")
            self.vals[i.res] = self.op(self.sty(i.ty), "OpVectorShuffle", a, b, *lanes); return
        if op == "call": self.call(i); return
        if op == "icall":
            # 10.INIX-715: a call through a function pointer. Function pointers need supportsFunctionPointers, which this device answers NO (as the Mac
            # does), so no pipeline can give the function one: the call is on a path the program does not take here. Its result is undefined.
            if "icall" not in self.refl: self.refl.append("icall")
            if i.res is not None and i.ty and i.ty[0] != "void": self.vals[i.res] = self.s.undef(self.sty(i.ty))
            return
        if op in ("br", "condbr", "ret", "unreachable", "switch"): self.terminator(i, bname); return
        raise Unsupported(f"instruction {op}")

    def def_use(self):
        """The defining instruction and the use count of each local of the function being translated."""
        defs = getattr(self, "_defs", None)
        if defs is None:
            defs = self._defs = {x.res: x for _, b in self.f.blocks for x in b if x.res}
        uses = getattr(self, "_use_count", None)
        if uses is None:
            uses = self._use_count = {}
            def constant(o):      # known when the pipeline is made: a function constant, or a test of one
                d = defs.get(o[1]) if o[0] == "local" else None
                if d is None: return o[0] != "local"
                if d.op == "load": return d.args[0][0] != "local"
                return d.op in ("icmp", "trunc", "zext", "xor") and all(constant(a) for a in d.args)
            for _, b in self.f.blocks:
                for x in b:
                    if x.op == "select" and constant(x.args[0]): continue      # the select folds away with the constant, so it is not a use (measured: fconst.scaled of 4.INIX-598)
                    for a in x.args:
                        if isinstance(a, tuple) and a and a[0] == "local": uses[a[1]] = uses.get(a[1], 0) + 1
        return defs, uses

    def narrow_after(self, i, st):
        """half(a) - half(b), with a and b floats: Apple's compiler does the operation in float and narrows the result (measured: Inferno's simpleLoupe, where the maximum
        difference from the Mac falls from 0.043 to 0.0024)."""
        if not {"fast", "reassoc"} & set(i.extra.get("flags", [])): return None
        defs, uses = self.def_use()
        def wide(o):
            d = defs.get(o[1]) if o[0] == "local" else None
            if d is None: return None
            # only the call: two fptrunc in the same shape stay apart (measured: Inferno's windTransition is same with them apart and different with them joined)
            if d.op == "call" and re.fullmatch(r"air\.convert\.f\.(v\d+)?f16\.f\.(v\d+)?f32", d.extra["callee"]): return d.args[0]
            return d if d.op == "fptrunc" and self.sty(d.extra["src"]) in (SF32, ("vec", st[1] if st[0] == "vec" else 0, SF32)) else None
        a, b = wide(i.args[0]), wide(i.args[1])
        # an LLVM fptrunc joins only against a value that is half already (measured: GPUImage3's vibrance, max(r, g, b) - half((r + g + b) / 3) taken in float);
        # two of them stay apart (Inferno's windTransition)
        if isinstance(a, llparse.Inst) and isinstance(b, llparse.Inst): return None
        trunc = isinstance(a, llparse.Inst) or isinstance(b, llparse.Inst)
        a, b = (x.args[0] if isinstance(x, llparse.Inst) else x for x in (a, b))
        if a is None and b is None: return None
        kept = set()     # lanes in which every conversion stays for another use. Apple's compiler works lane by lane (measured: crosswarpRTL reads one lane of the conversion elsewhere)
        if not any(w is not None and uses.get(o[1], 0) == 1 for w, o in ((a, i.args[0]), (b, i.args[1]))):
            if st[0] != "vec": return None
            for w, o in ((a, i.args[0]), (b, i.args[1])):
                if w is None: continue
                others = [x for _, bl in self.f.blocks for x in bl if x is not i and o in x.args]
                if not all(x.op == "extractelement" and x.args[1][0] == "const" for x in others): return None
                kept |= {x.args[1][3] for x in others}
            if len(kept) >= st[1]: return None
        wt = ("vec", st[1], ("float", 32)) if st[0] == "vec" else ("float", 32)
        def operand(w, o):      # the other side may be a half constant, which widens exactly (measured: Inferno's swirl and crosswarp, half(a) + 0.5)
            if w is not None: return self.val(w)
            return self.exact_cvt(wt, "OpFConvert", self.val(o), ("float", 16)) if o[0] != "local" or trunc else None
        p, q = operand(a, i.args[0]), operand(b, i.args[1])
        if p is None or q is None: return None
        r = self.op(wt, BIN[i.op], p, q); self.s.annot.append(f"OpDecorate {r} NoContraction")
        r = self.op(st, "OpFConvert", r)
        if kept:
            plain = self.op(st, BIN[i.op], self.val(i.args[0]), self.val(i.args[1])); self.s.annot.append(f"OpDecorate {plain} NoContraction")
            r = self.op(st, "OpVectorShuffle", r, plain, *[str(st[1] + k if k in kept else k) for k in range(st[1])])
        return r

    def fuse(self, i, st):
        """a * b + c as one fused multiply-add when both operations allow contraction."""
        if not {"fast", "contract"} & set(i.extra.get("flags", [])): return None
        defs, uses = self.def_use()
        def mul(o):   # a product with another use stays rounded: the compiler fuses only a product it can then drop (measured: fx_h16_ops, x * y + z with x * y used twice)
            d = defs.get(o[1]) if o[0] == "local" else None
            return d if d is not None and d.op == "fmul" and uses.get(o[1], 0) == 1 and {"fast", "contract"} & set(d.extra.get("flags", [])) else None
        x, y = i.args
        if i.op == "fadd":
            r = self.factored(i, st, mul)
            if r: return r
        if i.op == "fsub":
            m = mul(x)
            if m is None:
                m = mul(y)             # c - a * b, when a * b has no other use (measured: fx_h16_ops, x * y - z * w with x * y used twice)
                if m is None: return None
                return self.fused(st, self.op(st, "OpFNegate", self.val(m.args[0])), self.val(m.args[1]), self.val(x))
            p, q, cv = self.val(m.args[0]), self.val(m.args[1]), self.op(st, "OpFNegate", self.val(y))
            return self.fused(st, p, q, cv)
        mx, my = mul(x), mul(y)
        if mx is not None and my is not None:
            (m, c), (m2, c2) = (mx, y), (my, x)     # with two products, the first is fused (measured: 5 more GPUImage3 cases equal than any other choice)
            r = self.fused(st, self.val(m.args[0]), self.val(m.args[1]), self.val(c))
            lanes = {k for a in m.args for k in self.one_lanes(a)}
            if lanes and st[0] == "vec":     # that lane of the chosen product is its other factor, so the lane holds only the other product
                r2 = self.fused(st, self.val(m2.args[0]), self.val(m2.args[1]), self.val(c2))
                return self.op(st, "OpVectorShuffle", r, r2, *[str(st[1] + k if k in lanes else k) for k in range(st[1])])
            return r
        m, c = (my, x) if my is not None else (mx, y)
        if m is None:
            # (a * b + c) + v, the inner sum with no other use: Apple's compiler adds c + v first and fuses the product last (measured: MetalPetal's
            # bouncingBallCompute, all 1024 velocities equal to fma(a, b, c + v), 71% to fma(a, b, c) + v)
            for s, v in ((x, y), (y, x)):
                d = defs.get(s[1]) if s[0] == "local" else None
                if d is None or d.op != "fadd" or uses.get(s[1], 0) != 1 or not {"fast", "reassoc"} & set(d.extra.get("flags", [])): continue
                if not {"fast", "reassoc"} & set(i.extra.get("flags", [])): return None
                im, ic = (mul(d.args[0]), d.args[1]) if mul(d.args[0]) is not None else (mul(d.args[1]), d.args[0])
                if im is None or mul(ic) is not None: continue
                cv = self.op(st, "OpFAdd", self.val(ic), self.val(v)); self.s.annot.append(f"OpDecorate {cv} NoContraction")
                return self.fused(st, self.val(im.args[0]), self.val(im.args[1]), cv)
            return None
        return self.fused(st, self.val(m.args[0]), self.val(m.args[1]), self.val(c))

    def rank(self, o):
        """LLVM's Reassociate rank of a value: 0 for a constant, 3, 4, ... for the arguments, a fresh rank in its block for a phi, load or call (instructions it does
        not move), else the largest rank of its operands, plus 1 unless it is a negation."""
        if o[0] != "local": return 0
        rk = getattr(self, "_ranks", None)
        if rk is None:
            rk = self._ranks = {}
            for n, (_, name) in enumerate(self.f.params): rk[name] = 3 + n
            base = 2
            for _, b in self.f.blocks:
                base += 1; nxt = base << 16
                for x in b:
                    if x.res and x.op in ("phi", "load", "alloca", "call"):
                        nxt += 1; rk[x.res] = nxt
        name = o[1]
        if name in rk: return rk[name]
        d = self._defs.get(name)
        if d is None: rk[name] = 3; return 3
        r = 0
        for a in d.args:
            if isinstance(a, tuple) and a: r = max(r, self.rank(a))
        if d.op != "fneg": r += 1
        rk[name] = r
        return r

    def factored(self, i, st, mul):
        """A fast sum of three or more terms where two products share a factor (equal after merging identical operations), as LLVM's Reassociate rewrites it before
        the backend contracts: a * t + b * t = (a + b) * t, ranked above both, the terms ordered by rank, the two of lowest rank added first, each further term
        added in rank order, a product fused into the sum it is added to (measured: GPUImage3's hardLightBlend and overlayBlend, every byte equal to
        fma(ba - 2 (ba - br), oa - or, fma(1 - oa, br, or)))."""
        if not {"fast", "reassoc"} & set(i.extra.get("flags", [])): return None
        defs, uses = self.def_use()
        leaves, work = [], [i]      # in LLVM's LinearizeExprTree order: a stack of inner sums, each operand a leaf in turn or pushed
        while work:
            d0 = work.pop()
            for o in d0.args:
                d = defs.get(o[1]) if o[0] == "local" else None
                if d is not None and d.op == "fadd" and uses.get(o[1], 0) == 1 and {"fast", "reassoc"} & set(d.extra.get("flags", [])): work.append(d)
                else: leaves.append(o)
        if len(leaves) < 3 or len(leaves) > 16: return None
        def key(o, depth=0):
            d = defs.get(o[1]) if o[0] == "local" else None
            if d is None or depth > 8 or d.op not in ("fadd", "fsub", "fmul", "fneg", "extractelement"): return o
            return (d.op, tuple(key(a, depth + 1) for a in d.args))
        ops = []     # (rank, product factors or None, value)
        prods = {n: mul(o) for n, o in enumerate(leaves)}
        group = None
        for (n1, m1), (n2, m2) in itertools.combinations([(n, m) for n, m in prods.items() if m is not None], 2):
            for f1, f2 in itertools.product(range(2), range(2)):
                if key(m1.args[f1]) == key(m2.args[f2]): group = (n1, m1, f1, n2, m2, f2); break
            if group: break
        if group is None: return None    # without a shared factor the sum keeps the order the front end left (measured: GPUImage3's divideBlend, exclusionBlend, yuvConversion)
        nc = lambda r: (self.s.annot.append(f"OpDecorate {r} NoContraction"), r)[1]
        for n, o in enumerate(leaves):
            if group and n in (group[0], group[3]): continue
            m = prods[n]
            ops.append((self.rank(o), (m.args[0], m.args[1]) if m is not None else None, o))
        if group:
            n1, m1, f1, n2, m2, f2 = group
            k = nc(self.op(st, "OpFAdd", self.val(m1.args[1 - f1]), self.val(m2.args[1 - f2])))
            r = max(self.rank(m1.args[1 - f1]), self.rank(m2.args[1 - f2]), self.rank(m1.args[f1])) + 2
            ops.append((r, ("val", k, m1.args[f1]), None))
        ops.sort(key=lambda e: -e[0])
        def factors(e):
            if e[1] is None: return None
            if e[1][0] == "val": return e[1][1], self.val(e[1][2])
            return self.val(e[1][0]), self.val(e[1][1])
        def value(e):
            f = factors(e)
            return nc(self.op(st, "OpFMul", *f)) if f else self.val(e[2])
        l, r = ops[-2], ops[-1]
        if factors(l): acc = self.fused(st, *factors(l), value(r))
        elif factors(r): acc = self.fused(st, *factors(r), value(l))
        else: acc = nc(self.op(st, "OpFAdd", value(l), value(r)))
        for e in reversed(ops[:-2]):
            acc = self.fused(st, *factors(e), acc) if factors(e) else nc(self.op(st, "OpFAdd", acc, value(e)))
        return acc

    def one_lanes(self, o):
        """Lanes of a fast vector sum that cancel to 1: (1 - a) + v with a = v[k]. Apple's compiler works lane by lane and folds these (measured: GPUImage3's MultiplyBlend alpha)."""
        if o[0] != "local": return set()
        defs = self._defs; d = defs.get(o[1])
        if d is None or d.op != "fadd" or not {"fast", "reassoc"} & set(d.extra.get("flags", [])): return set()
        out = set()
        for u, v in (d.args, d.args[::-1]):
            sh = defs.get(u[1]) if u[0] == "local" else None
            if sh is None or sh.op != "shufflevector": continue
            ins = defs.get(sh.args[0][1]) if sh.args[0][0] == "local" else None
            if ins is None or ins.op != "insertelement": continue
            sub = defs.get(ins.args[1][1]) if ins.args[1][0] == "local" else None
            if sub is None or sub.op != "fsub" or sub.args[0][0] == "local" or sub.args[1][0] != "local": continue
            if sub.args[0][2] != "fp" or sub.args[0][3] != 1.0: continue
            ext = defs.get(sub.args[1][1])
            if ext is not None and ext.op == "extractelement" and ext.args[0] == v and ext.args[1][0] == "const": out.add(ext.args[1][3])
        return out

    def fused(self, st, p, q, c):
        """p * q + c rounded once."""
        if FMA == "wide":
            # Some drivers (lavapipe) lower Fma to a separate multiply and add. In the next wider type the product is exact, so one rounding of the sum
            # there and one back gives the fused result except in rare double-rounding cases.
            et = st[2] if st[0] == "vec" else st
            wt = ("float", et[1] * 2)
            if et[1] in (16, 32):
                wst = ("vec", st[1], wt) if st[0] == "vec" else wt
                wp, wq, wc = (self.op(wst, "OpFConvert", v) for v in (p, q, c))
                prod = self.op(wst, "OpFMul", wp, wq); self.s.annot.append(f"OpDecorate {prod} NoContraction")
                tot = self.op(wst, "OpFAdd", prod, wc); self.s.annot.append(f"OpDecorate {tot} NoContraction")
                return self.op(st, "OpFConvert", tot)
        r = self.ext(st, "Fma", [p, q, c]); self.s.annot.append(f"OpDecorate {r} NoContraction")   # else a driver may merge fused pairs into a lerp of its own
        return r

    def trig_wide(self, st, et, base, v):
        """sin, cos or tan through double. Apple's stay within 2 ULP of the true value at any argument (measured: fx_f32_fn, and fx_h16_fn over every half); a driver's float
        sine loses precision as the argument grows, which noise functions like fract(sin(x) * 43758.5453) show at once. Reduction by pi / 2 in two parts, then Taylor series
        on [-pi / 4, pi / 4]; devices without doubles keep the driver's function."""
        return self.trig_wide_d(st, base, self.op(("vec", st[1], ("float", 64)) if st[0] == "vec" else ("float", 64), "OpFConvert", v))

    def sinpi(self, st, et, base, v):
        """sinpi and cospi: x - 2 * rint(x / 2) is exact, then sin or cos of pi times that (through double where the device has it)."""
        s = self.s
        def nc(r): s.annot.append(f"OpDecorate {r} NoContraction"); return r
        def k(t, x):
            c = s.c(t, x)
            return s.composite(("vec", st[1], t), [c] * st[1]) if st[0] == "vec" else c
        n = self.ext(st, "RoundEven", [nc(self.op(st, "OpFMul", v, k(et, 0.5)))])
        r = nc(self.op(st, "OpFSub", v, nc(self.op(st, "OpFMul", n, k(et, 2.0)))))
        name = "sin" if base == "sinpi" else "cos"
        if DIV == "wide" and et == SF32:
            D = ("float", 64); wst = ("vec", st[1], D) if st[0] == "vec" else D
            res = self.trig_wide_d(st, name, nc(self.op(wst, "OpFMul", self.op(wst, "OpFConvert", r), k(D, math.pi))))
        else:
            res = self.ext(st, "Sin" if name == "sin" else "Cos", [nc(self.op(st, "OpFMul", r, k(et, math.pi)))])
        # the exact zeros, as Apple's (fx646 u_sinpi, u_cospi): sinpi of any integer, -0 and negative subnormals included, is +0, cospi of an integer plus a half +0
        bt = ("vec", st[1], SB) if st[0] == "vec" else SB
        if name == "sin":
            if DIV == "wide" and et == SF32:   # Apple's sinpi below 2^-31 is x * float(pi) in float, subnormals as zeros (fx646 u_sinpi: bit-exact on all such inputs)
                tiny = self.op(bt, "OpFOrdLessThan", self.ext(st, "FAbs", [v]), k(et, 2.0 ** -31))
                res = self.op(st, "OpSelect", tiny, self.apple_scalar(st, lambda t: self.apple_ftz(nc(self.op(SF32, "OpFMul", self.apple_ftz(t), self.s.c(SF32, float(struct.unpack("<f", struct.pack("<f", math.pi))[0]))))), v), res)
            return self.op(st, "OpSelect", self.op(bt, "OpFOrdEqual", r, k(et, 0.0)), k(et, 0.0), res)
        return self.op(st, "OpSelect", self.op(bt, "OpFOrdEqual", self.ext(st, "FAbs", [r]), k(et, 0.5)), k(et, 0.0), res)

    def trig_wide_d(self, st, base, x):
        s = self.s; D = ("float", 64); wst = ("vec", st[1], D) if st[0] == "vec" else D
        bt = ("vec", st[1], SB) if st[0] == "vec" else SB
        def k(x):
            c = s.c(D, x)
            return s.composite(wst, [c] * st[1]) if st[0] == "vec" else c
        def nc(r): s.annot.append(f"OpDecorate {r} NoContraction"); return r
        fma = lambda a, b, c: nc(self.ext(wst, "Fma", [a, b, c]))
        q = self.ext(wst, "RoundEven", [nc(self.op(wst, "OpFMul", x, k(0.6366197723675814)))])
        neg = nc(self.op(wst, "OpFNegate", q))
        r = fma(neg, k(1.5707963267948966), x)
        r = fma(neg, k(6.123233995736766e-17), r)
        r2 = nc(self.op(wst, "OpFMul", r, r))
        def poly(cs):
            a = k(cs[-1])
            for c in reversed(cs[:-1]): a = fma(a, r2, k(c))
            return a
        sn = nc(self.op(wst, "OpFMul", r, poly([1.0, -1 / 6, 1 / 120, -1 / 5040, 1 / 362880, -1 / 39916800, 1 / 6227020800])))
        cs = poly([1.0, -1 / 2, 1 / 24, -1 / 720, 1 / 40320, -1 / 3628800, 1 / 479001600])
        n = nc(self.op(wst, "OpFSub", q, nc(self.op(wst, "OpFMul", k(4.0), self.ext(wst, "Floor", [nc(self.op(wst, "OpFMul", q, k(0.25)))])))))     # q mod 4
        is_ = lambda m: self.op(bt, "OpFOrdEqual", n, k(float(m)))
        sel = lambda c, a, b: self.op(wst, "OpSelect", c, a, b)
        nsn, ncs = self.op(wst, "OpFNegate", sn), self.op(wst, "OpFNegate", cs)
        if base == "sin": r = sel(is_(0), sn, sel(is_(1), cs, sel(is_(2), nsn, ncs)))
        elif base == "cos": r = sel(is_(0), cs, sel(is_(1), nsn, sel(is_(2), ncs, sn)))
        else:
            sa, ca = sel(is_(0), sn, sel(is_(1), cs, sel(is_(2), nsn, ncs))), sel(is_(0), cs, sel(is_(1), nsn, sel(is_(2), ncs, sn)))
            r = self.op(wst, "OpFDiv", sa, ca)
        et = st[2] if st[0] == "vec" else st
        if et == ("float", 16):   # Apple's half sin, cos and tan give the one NaN 0x7E00, whatever the input's payload (fx_h16_fn)
            fst = ("vec", st[1], SF32) if st[0] == "vec" else SF32
            r = self.op(fst, "OpFConvert", r); qn = s.c(SF32, float("nan"))
            r = self.op(fst, "OpSelect", self.op(bt, "OpIsNan", r), s.composite(fst, [qn] * st[1]) if st[0] == "vec" else qn, r)
        return self.op(st, "OpFConvert", r)

    # ---- Apple's float functions (4.INIX-646) ------------------------------------------------------------------------------------------------------------------------------
    # Measured over every float input (fx646, docs/research/inix-646-apple-float-functions.md): the reciprocal and reciprocal square root are tables by mantissa (and
    # exponent parity), exp2 a table by the input's 23-bit fixed-point fraction, log2 three tables and a truncation rule. A fast divide is x * rcp(y), sqrt x * rsqrt(x),
    # exp exp2(x * log2(e)), log log2(x) * ln 2 and pow exp2(y * log2(x)), all in float. Each table entry is Apple's result minus a reference computed here in double with
    # additions and multiplications only (correctly rounded on every Vulkan device), so the result is Apple's bits. Needs a double-capable device (DIV == "wide").
    def apple_scalar(self, st, fn, *vals):
        if st[0] != "vec": return fn(*vals)
        parts = [fn(*[self.op(SF32, "OpCompositeExtract", v, str(j)) for v in vals]) for j in range(st[1])]
        return self.op(st, "OpCompositeConstruct", *parts)

    def _am(self):
        """Shorthands for the apple_* emitters: (double constant, float constant, uint constant, NoContraction double op, binary op)."""
        s = self.s; D = ("float", 64)
        def nc(r): s.annot.append(f"OpDecorate {r} NoContraction"); return r
        dop = lambda name, a, b: nc(self.op(D, name, a, b))
        return (lambda x: s.c(D, float(x))), (lambda x: s.c(SF32, float(x))), self.u32, dop, nc

    def apple_delta(self, off, idx, bits):
        """Signed table entry idx (uint) of `bits` bits at byte offset off of the tables."""
        per = 32 // bits; lg = per.bit_length() - 1
        w = self.op(SU32, "OpShiftRightLogical", idx, self.u32(lg))
        a = self.op(SU64, "OpIAdd", self.table_entry(SLOT_MATH), self.op(SU64, "OpIAdd", self.u64(off), self.op(SU64, "OpUConvert", self.op(SU32, "OpShiftLeftLogical", w, self.u32(2)))))
        word = self.psb_load(a, SU32, 4)
        sh = self.op(SU32, "OpIMul", self.op(SU32, "OpBitwiseAnd", idx, self.u32(per - 1)), self.u32(bits))
        v = self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpShiftRightLogical", word, sh), self.u32((1 << bits) - 1))
        h = self.u32(1 << (bits - 1))
        return self.op(SU32, "OpISub", self.op(SU32, "OpBitwiseXor", v, h), h)

    def apple_tbits(self, d, off, idx, bits):
        """Bits of float(d) plus the table entry."""
        return self.op(SU32, "OpIAdd", self.op(SU32, "OpBitcast", self.op(SF32, "OpFConvert", d)), self.apple_delta(off, idx, bits))

    def apple_one_m(self, m):
        """1.m as a double, from the 23 mantissa bits m."""
        return self.op(("float", 64), "OpFConvert", self.op(SF32, "OpBitcast", self.op(SU32, "OpBitwiseOr", m, self.u32(0x3F800000))))

    def apple_parts(self, x):
        b = self.op(SU32, "OpBitcast", x)
        sg = self.op(SU32, "OpBitwiseAnd", b, self.u32(0x80000000)); a = self.op(SU32, "OpBitwiseAnd", b, self.u32(0x7FFFFFFF))
        m = self.op(SU32, "OpBitwiseAnd", a, self.u32(0x7FFFFF)); e = self.op(SU32, "OpShiftRightLogical", a, self.u32(23))
        return sg, a, m, e

    def apple_recip_d(self, v, y, n):
        dc, _, _, dop, _ = self._am()
        for _ in range(n): y = dop("OpFMul", y, dop("OpFSub", dc(2), dop("OpFMul", v, y)))
        return y

    def apple_sel(self, cond, a, b, ty=SU32): return self.op(ty, "OpSelect", cond, a, b)

    def apple_ftz(self, x):
        """A subnormal as a zero of its sign, as Apple's float arithmetic reads and writes it."""
        b = self.op(SU32, "OpBitcast", x)
        sub = self.op(SB, "OpIEqual", self.op(SU32, "OpBitwiseAnd", b, self.u32(0x7F800000)), self.u32(0))
        return self.op(SF32, "OpBitcast", self.apple_sel(sub, self.op(SU32, "OpBitwiseAnd", b, self.u32(0x80000000)), b))

    def apple_rcp(self, x):
        """Apple's 1 / x: the table by mantissa, scaled; a zero or subnormal input gives infinity and a subnormal result zero (measured: fx646 u_rcp, all inputs)."""
        dc, fc, uc, dop, nc = self._am()
        sg, a, m, e = self.apple_parts(x)
        v = self.apple_one_m(m)
        y = self.apple_recip_d(v, dop("OpFSub", dc(24 / 17), dop("OpFMul", dc(8 / 17), v)), 5)
        t = self.apple_tbits(y, MATH_RCP, m, 2)
        re = self.op(SU32, "OpISub", self.op(SU32, "OpIAdd", self.op(SU32, "OpShiftRightLogical", t, uc(23)), uc(127)), e)
        r = self.op(SU32, "OpBitwiseOr", sg, self.op(SU32, "OpBitwiseOr", self.op(SU32, "OpShiftLeftLogical", re, uc(23)), self.op(SU32, "OpBitwiseAnd", t, uc(0x7FFFFF))))
        r = self.apple_sel(self.op(SB, "OpSLessThanEqual", re, uc(0)), sg, r)
        r = self.apple_sel(self.op(SB, "OpULessThan", a, uc(0x800000)), self.op(SU32, "OpBitwiseOr", sg, uc(0x7F800000)), r)
        r = self.apple_sel(self.op(SB, "OpIEqual", a, uc(0x7F800000)), sg, r)
        r = self.apple_sel(self.op(SB, "OpUGreaterThan", a, uc(0x7F800000)), uc(0x7FC00000), r)
        return self.op(SF32, "OpBitcast", r)

    def apple_rsqrt(self, x):
        """Apple's rsqrt: the table over [1, 4) by exponent parity and mantissa, scaled (measured: fx646 u_rsqrt, all inputs)."""
        dc, fc, uc, dop, nc = self._am()
        sg, a, m, e = self.apple_parts(x)
        eu = self.op(SU32, "OpISub", e, uc(127)); p = self.op(SU32, "OpBitwiseAnd", eu, uc(1))
        v = dop("OpFMul", self.apple_one_m(m), self.apple_sel(self.op(SB, "OpIEqual", p, uc(1)), dc(2), dc(1), ("float", 64)))
        y = dop("OpFSub", dc(1.2), dop("OpFMul", dc(0.18), v))
        for _ in range(7):
            t = dop("OpFMul", dop("OpFMul", v, y), y); y = dop("OpFMul", y, dop("OpFSub", dc(1.5), dop("OpFMul", dc(0.5), t)))
        t = self.apple_tbits(y, MATH_RSQRT, self.op(SU32, "OpBitwiseOr", self.op(SU32, "OpShiftLeftLogical", p, uc(23)), m), 2)
        re = self.op(SU32, "OpISub", self.op(SU32, "OpShiftRightLogical", t, uc(23)), self.op(SU32, "OpShiftRightArithmetic", self.op(SU32, "OpISub", eu, p), uc(1)))
        r = self.op(SU32, "OpBitwiseOr", self.op(SU32, "OpShiftLeftLogical", re, uc(23)), self.op(SU32, "OpBitwiseAnd", t, uc(0x7FFFFF)))
        r = self.apple_sel(self.op(SB, "OpIEqual", a, uc(0x7F800000)), uc(0), r)
        r = self.apple_sel(self.op(SB, "OpINotEqual", sg, uc(0)), uc(0x7FC00000), r)
        r = self.apple_sel(self.op(SB, "OpULessThan", a, uc(0x800000)), self.op(SU32, "OpBitwiseOr", sg, uc(0x7F800000)), r)
        r = self.apple_sel(self.op(SB, "OpUGreaterThan", a, uc(0x7F800000)), uc(0x7FC00000), r)
        return self.op(SF32, "OpBitcast", r)

    def apple_canon(self, f):
        """A NaN result as Apple's 0x7FC00000."""
        return self.apple_sel(self.op(SB, "OpIsNan", f), self.s.c(SF32, float("nan")), f, SF32)

    def apple_sqrt(self, x):
        """Apple's sqrt: x * rsqrt(x); a zero or subnormal input gives x * 0, infinity itself (measured: fx646 u_sqrt, all inputs)."""
        dc, fc, uc, dop, nc = self._am()
        a = self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpBitcast", x), uc(0x7FFFFFFF))
        r = self.apple_canon(nc(self.op(SF32, "OpFMul", x, self.apple_rsqrt(x))))
        z = self.op(SF32, "OpBitcast", self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpBitcast", x), uc(0x80000000)))
        r = self.apple_sel(self.op(SB, "OpULessThan", a, uc(0x800000)), z, r, SF32)
        return self.apple_sel(self.op(SB, "OpFOrdEqual", x, fc(float("inf"))), x, r, SF32)

    def apple_exp2(self, x):
        """Apple's exp2: the input truncated to 23 fraction bits, x = n + k / 2^23, then the table by k scaled by 2^n; a subnormal result is zero, and inputs in
        (-2^-23, 0) give 1 (measured: fx646 u_exp2, all inputs)."""
        dc, fc, uc, dop, nc = self._am(); D = ("float", 64)
        xd = self.op(D, "OpFConvert", self.ext(SF32, "FClamp", [x, fc(-200), fc(200)]))
        q = self.ext(D, "Floor", [dop("OpFMul", xd, dc(2.0 ** 23))])
        n = self.ext(D, "Floor", [dop("OpFMul", q, dc(2.0 ** -23))])
        kd = dop("OpFSub", q, dop("OpFMul", n, dc(2.0 ** 23)))
        k = self.op(SU32, "OpConvertFToU", kd)
        t = dop("OpFMul", dop("OpFSub", dop("OpFMul", kd, dc(2.0 ** -23)), dc(0.5)), dc(0.6931471805599453))
        pp = dc(1.0 / math.factorial(14))
        for j in range(13, -1, -1): pp = dop("OpFAdd", dop("OpFMul", pp, t), dc(1.0 / math.factorial(j)))
        eb = self.apple_tbits(dop("OpFMul", pp, dc(1.4142135623730951)), MATH_EXP2, k, 2)
        re = self.op(SU32, "OpIAdd", self.op(SU32, "OpShiftRightLogical", eb, uc(23)), self.op(SU32, "OpConvertFToS", n))
        r = self.op(SU32, "OpBitwiseOr", self.op(SU32, "OpShiftLeftLogical", re, uc(23)), self.op(SU32, "OpBitwiseAnd", eb, uc(0x7FFFFF)))
        r = self.apple_sel(self.op(SB, "OpSLessThanEqual", re, uc(0)), uc(0), r)
        r = self.apple_sel(self.op(SB, "OpSGreaterThanEqual", re, uc(255)), uc(0x7F800000), r)
        r = self.op(SF32, "OpBitcast", r)
        r = self.apple_sel(self.op(SB, "OpLogicalAnd", self.op(SB, "OpFOrdLessThan", x, fc(0)), self.op(SB, "OpFOrdGreaterThan", x, fc(-2.0 ** -23))), fc(1), r, SF32)
        return self.apple_sel(self.op(SB, "OpIsNan", x), self.s.c(SF32, float("nan")), r, SF32)

    def apple_log2_ref(self, v):
        """log2 of v in [1, 2) in double: 2 atanh((t - 1) / (t + 1)) / ln 2 with t = v or v / 2 (and 1 added), the reciprocal by Newton steps."""
        dc, fc, uc, dop, nc = self._am(); D = ("float", 64)
        hi = self.op(SB, "OpFOrdGreaterThanEqual", v, dc(1.4142135623730951))
        t = self.apple_sel(hi, dop("OpFMul", v, dc(0.5)), v, D); c = self.apple_sel(hi, dc(1), dc(0), D)
        inv = self.apple_recip_d(dop("OpFAdd", t, dc(1)), dc(0.5), 5)
        sv = dop("OpFMul", dop("OpFSub", t, dc(1)), inv); s2 = dop("OpFMul", sv, sv)
        pp = dc(1.0 / 25)
        for k in range(11, -1, -1): pp = dop("OpFAdd", dop("OpFMul", pp, s2), dc(1.0 / (2 * k + 1)))
        return dop("OpFAdd", c, dop("OpFMul", dop("OpFMul", dop("OpFMul", sv, pp), dc(2)), dc(1.4426950408889634)))

    def apple_log2(self, x):
        """Apple's log2: tables over [1, 2) and [0.5, 1); elsewhere e + L truncated towards zero, where L is log2 of the mantissa known to 2^-24 from the [1, 2) table
        (from the [2, 2 + 1/16) table near 1), rounded down for e >= 1 and up for e <= -2 (measured: fx646 u_log2, all inputs)."""
        dc, fc, uc, dop, nc = self._am(); D = ("float", 64)
        sg, a, m, e = self.apple_parts(x)
        eu = self.op(SU32, "OpISub", e, uc(127))
        L = self.apple_log2_ref(self.apple_one_m(m))
        t0 = self.apple_tbits(L, MATH_LOG0, m, 4)
        tm1 = self.apple_tbits(dop("OpFSub", L, dc(1)), MATH_LOGM1, m, 4)
        small = self.op(SB, "OpULessThan", m, uc(1 << 18))
        t1 = self.apple_tbits(dop("OpFAdd", L, dc(1)), MATH_LOG1, self.ext(SU32, "UMin", [m, uc((1 << 18) - 1)]), 4)
        f2d = lambda bits: self.op(D, "OpFConvert", self.op(SF32, "OpBitcast", bits))
        g = self.ext(D, "Floor", [dop("OpFMul", self.apple_sel(small, dop("OpFSub", f2d(t1), dc(1)), f2d(t0), D), dc(2.0 ** 24))])
        ed = self.op(D, "OpConvertSToF", eu)
        up = self.op(SB, "OpSGreaterThanEqual", eu, uc(1))
        y = dop("OpFAdd", ed, dop("OpFMul", self.apple_sel(up, g, dop("OpFAdd", g, dc(1)), D), dc(2.0 ** -24)))
        f = nc(self.op(SF32, "OpFConvert", y))                  # to float, then towards zero (exact: RADV folds the round trip otherwise)
        over = self.op(SB, "OpFOrdGreaterThan", nc(self.ext(D, "FAbs", [nc(self.op(D, "OpFConvert", f))])), nc(self.ext(D, "FAbs", [y])))
        rb = self.op(SU32, "OpBitcast", f); rb = self.apple_sel(over, self.op(SU32, "OpISub", rb, uc(1)), rb)
        rb = self.apple_sel(self.op(SB, "OpLogicalAnd", self.op(SB, "OpLogicalNot", up), self.op(SB, "OpIEqual", m, uc(0))), self.op(SU32, "OpBitcast", self.op(SF32, "OpConvertSToF", eu)), rb)
        rb = self.apple_sel(self.op(SB, "OpIEqual", eu, uc(0)), t0, self.apple_sel(self.op(SB, "OpIEqual", eu, uc(0xFFFFFFFF)), tm1, rb))
        rb = self.apple_sel(self.op(SB, "OpIEqual", a, uc(0x7F800000)), uc(0x7F800000), rb)
        rb = self.apple_sel(self.op(SB, "OpINotEqual", sg, uc(0)), uc(0x7FC00000), rb)
        rb = self.apple_sel(self.op(SB, "OpULessThan", a, uc(0x800000)), uc(0xFF800000), rb)
        rb = self.apple_sel(self.op(SB, "OpUGreaterThan", a, uc(0x7F800000)), uc(0x7FC00000), rb)
        return self.op(SF32, "OpBitcast", rb)

    def apple_exp(self, x):
        dc, fc, uc, dop, nc = self._am()
        return self.apple_exp2(nc(self.op(SF32, "OpFMul", x, fc(1.4426950408889634))))

    def apple_log(self, x):
        dc, fc, uc, dop, nc = self._am()
        return self.apple_canon(nc(self.op(SF32, "OpFMul", self.apple_log2(x), fc(0.6931471805599453))))

    def apple_div(self, x, y):
        dc, fc, uc, dop, nc = self._am()
        """Apple's float divide: x * rcp(y), subnormals flushed, a NaN canonical (measured: fx646 b_div against b_mul, sampled pairs)."""
        return self.apple_canon(self.apple_ftz(nc(self.op(SF32, "OpFMul", self.apple_ftz(x), self.apple_rcp(y)))))

    def apple_fmod(self, x, y):
        """Apple's fast fmod: fma(-y, trunc(x / y), x), the divide as above (measured: fx646 b_fmod against c_fmod_b, sampled pairs)."""
        dc, fc, uc, dop, nc = self._am()
        q = self.ext(SF32, "Trunc", [self.apple_div(x, y)])
        r = nc(self.ext(SF32, "Fma", [self.op(SF32, "OpFNegate", self.apple_ftz(y)), q, self.apple_ftz(x)]))
        return self.apple_canon(self.apple_ftz(r))

    def apple_powr(self, x, y):
        dc, fc, uc, dop, nc = self._am()
        return self.apple_exp2(nc(self.op(SF32, "OpFMul", y, self.apple_log2(x))))

    def apple_pow(self, x, y):
        """Apple's fast pow: exp2(y * log2(|x|)); a negative x with an integer y gives that with the sign of x^y, with another y NaN; subnormals are
        zeros, a zero or -inf x follows IEEE (signed for an odd integer y), y = 0 gives 1 and y = 1 gives x (measured: fx646 b_pow, sampled pairs)."""
        dc, fc, uc, dop, nc = self._am()
        x0, x = x, self.apple_ftz(x); y = self.apple_ftz(y)
        r = self.apple_powr(self.ext(SF32, "FAbs", [x]), y)
        yi = self.op(SB, "OpFOrdEqual", self.ext(SF32, "Trunc", [y]), y)
        h = nc(self.op(SF32, "OpFMul", y, fc(0.5)))
        odd = self.op(SB, "OpFOrdNotEqual", self.ext(SF32, "Trunc", [h]), h)
        ninf = self.op(SB, "OpFOrdEqual", x, fc(float("-inf")))
        neg = self.op(SB, "OpLogicalAnd", self.op(SB, "OpFOrdLessThan", x, fc(0)), self.op(SB, "OpLogicalNot", ninf))
        sr = self.apple_sel(odd, self.op(SF32, "OpFNegate", r), r, SF32)
        r2 = self.apple_sel(yi, sr, self.s.c(SF32, float("nan")), SF32)
        r = self.apple_sel(neg, r2, r, SF32)
        nz = self.op(SB, "OpLogicalAnd", self.op(SB, "OpFOrdEqual", x, fc(0)), self.op(SB, "OpINotEqual", self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpBitcast", x), uc(0x80000000)), uc(0)))
        nz = self.op(SB, "OpLogicalOr", nz, ninf)   # -inf as -0: IEEE, signed only for an odd integer y (fx_h16_fn: half pow(-inf, y) is +inf)
        r = self.apple_sel(self.op(SB, "OpLogicalAnd", nz, yi), sr, r, SF32)
        r = self.apple_sel(self.op(SB, "OpFOrdEqual", y, fc(1)), x0, r, SF32)
        return self.apple_canon(self.apple_sel(self.op(SB, "OpFOrdEqual", y, fc(0)), fc(1), r, SF32))

    def ptr_add(self, kind, base, o):
        if not o: return base
        return self.op(SU64, "OpIAdd", base, self.u64(o)) if kind in ("addr64", "gen") else self.op(SU32, "OpIAdd", base, self.u32(o))

    def mem_chunks(self, n, align):
        o = 0
        while o < n:
            k = 4 if align >= 4 and n - o >= 4 else 2 if align >= 2 and n - o >= 2 else 1
            yield o, ("int", 8 * k); o += k

    def mem_copy(self, i):
        d, s_, n = i.args[0], i.args[1], i.args[2]
        if n[0] != "const" or n[3] > 4096: raise Unsupported("llvm.memcpy of a length not known or over 4096 bytes")
        dk, sk = self.kind_of(d), self.kind_of(s_)
        if dk is None or sk is None: raise Unsupported("llvm.memcpy through a pointer of unknown kind")
        dv, sv = self.val(d), self.val(s_)
        al = min(i.extra.get("align", 1) or 1, 4)
        for o, t in self.mem_chunks(n[3], max(al, 4) if dk not in ("addr64", "gen") and sk not in ("addr64", "gen") else 1):
            self.mem_store(dk, self.ptr_add(dk, dv, o), t, self.mem_load(sk, self.ptr_add(sk, sv, o), t, 1), 1)

    def mem_set(self, i):
        d, b, n = i.args[0], i.args[1], i.args[2]
        if n[0] != "const" or n[3] > 4096 or b[0] != "const": raise Unsupported("llvm.memset of a length or value not known, or over 4096 bytes")
        dk = self.kind_of(d)
        if dk is None: raise Unsupported("llvm.memset through a pointer of unknown kind")
        dv = self.val(d); byte = (b[3] if b[2] == "int" else 0) & 0xFF
        for o, t in self.mem_chunks(n[3], 4 if dk not in ("addr64", "gen") else 1):
            self.mem_store(dk, self.ptr_add(dk, dv, o), t, self.s.c(t, int.from_bytes(bytes([byte]) * (t[1] // 8), "little")), 1)

    def simd(self, i, c):
        """Metal's simd_* over a simdgroup as Vulkan's subgroup operations (scope Subgroup = 3). air.simd_<op>.[su.]<type>."""
        m = re.fullmatch(r"air\.simd_([a-z_]+)(?:\.(?:([su])\.)?(.+))?", c)
        if not m: raise Unsupported(f"call {c}")
        what, sign, _ = m.groups(); s = self.s; args = i.args
        st = self.sty(i.ty); et = st[2] if st[0] == "vec" else st
        fl = et[0] == "float"
        if self.tile_collective_width:
            if what == "sum":
                # Combine pairs across the full Metal SIMD group in a fixed order.
                result = self.val(args[0])
                for bit in (16, 8, 4, 2, 1):
                    peer = self.op(SU32, "OpBitwiseXor", self.tile_local_index, self.u32(bit))
                    result = self.op(st, "OpFAdd", result, self.tile_exchange(st, result, peer))
                self.vals[i.res] = result
                return
            self.simd_fill(i, what)
            return
        for cp in ("GroupNonUniform",): s.caps.add(cp)
        sub = self.u32(3)
        arith = {"sum": ("FAdd", "IAdd"), "product": ("FMul", "IMul"), "max": ("FMax", "SMax" if sign == "s" else "UMax"), "min": ("FMin", "SMin" if sign == "s" else "UMin"),
                 "and": (None, "BitwiseAnd"), "or": (None, "BitwiseOr"), "xor": (None, "BitwiseXor")}
        for pre, group in (("prefix_inclusive_", "InclusiveScan"), ("prefix_exclusive_", "ExclusiveScan"), ("", "Reduce")):
            if what.startswith(pre) and what[len(pre):] in arith:
                op = arith[what[len(pre):]][0 if fl else 1]
                if op is None: break
                s.caps.add("GroupNonUniformArithmetic")
                self.vals[i.res] = self.op(st, f"OpGroupNonUniform{op}", sub, group, self.val(args[0])); return
        def idx(a, t):
            v = self.val(a); ty = self.sty(t)
            return v if ty == SU32 else self.op(SU32, "OpUConvert", v)
        if what in ("shuffle", "shuffle_xor", "shuffle_down", "shuffle_up"):
            s.caps.add("GroupNonUniformShuffle" if what in ("shuffle", "shuffle_xor") else "GroupNonUniformShuffleRelative")
            name = {"shuffle": "Shuffle", "shuffle_xor": "ShuffleXor", "shuffle_down": "ShuffleDown", "shuffle_up": "ShuffleUp"}[what]
            self.vals[i.res] = self.op(st, f"OpGroupNonUniform{name}", sub, self.val(args[0]), idx(args[1], i.extra["argty"][1])); return
        if what == "ballot" and st in (SU64, SU32):   # 10.INIX-717: simd_ballot as the low 64 bits of the subgroup ballot (a simdgroup has at most 64 lanes)
            s.caps.add("GroupNonUniformBallot"); b = self.op(("vec", 4, SU32), "OpGroupNonUniformBallot", sub, self.val(args[0]))
            lo = self.op(SU32, "OpCompositeExtract", b, "0")
            if st == SU32: self.vals[i.res] = lo; return
            hi = self.op(SU64, "OpUConvert", self.op(SU32, "OpCompositeExtract", b, "1"))
            self.vals[i.res] = self.op(SU64, "OpBitwiseOr", self.op(SU64, "OpUConvert", lo), self.op(SU64, "OpShiftLeftLogical", hi, self.u64(32))); return
        if what in ("any", "all") and st == SB:   # 10.INIX-717
            s.caps.add("GroupNonUniformVote"); self.vals[i.res] = self.op(SB, f"OpGroupNonUniform{what.title()}", sub, self.val(args[0])); return
        if what == "is_first":   # 10.INIX-717: the lowest active lane
            self.vals[i.res] = self.op(SB, "OpGroupNonUniformElect", sub); return
        if what == "broadcast_first":
            s.caps.add("GroupNonUniformBallot"); self.vals[i.res] = self.op(st, "OpGroupNonUniformBroadcastFirst", sub, self.val(args[0])); return
        if what == "broadcast":
            s.caps.add("GroupNonUniformShuffle"); self.vals[i.res] = self.op(st, "OpGroupNonUniformShuffle", sub, self.val(args[0]), idx(args[1], i.extra["argty"][1])); return
        if what in ("shuffle_and_fill_down", "shuffle_and_fill_up"): self.simd_fill(i, what); return
        raise Unsupported(f"call {c}")

    def simd_fill(self, i, what):
        """10.INIX-719: simd_shuffle_and_fill_down(data, filling, delta[, modulo]) and _up, within groups of `modulo` lanes (the simdgroup without it): lane b + k takes data
        from lane b + k + delta when that is in its group, else filling from lane b + k + delta - modulo (up: b + k - delta, else filling from b + k - delta + modulo)."""
        s = self.s; a, at = i.args, i.extra["argty"]; st = self.sty(i.ty)
        if not self.tile_collective_width:
            s.caps.update(("GroupNonUniform", "GroupNonUniformShuffle"))
        u = lambda x, t: (lambda v: v if self.sty(t) == SU32 else self.op(SU32, "OpUConvert", v))(self.val(x))
        lane = (self.tile_subgroup_value("SubgroupLocalInvocationId") if self.tile_collective_width
                else self.op(SU32, "OpLoad", self.builtin("SubgroupLocalInvocationId", SU32)))
        d = u(a[2], at[2])
        m = u(a[3], at[3]) if len(a) > 3 else self.op(SU32, "OpLoad", self.builtin("SubgroupSize", SU32))
        k = self.op(SU32, "OpUMod", lane, m); base = self.op(SU32, "OpISub", lane, k)
        if what == "shuffle_and_fill_down":
            j = self.op(SU32, "OpIAdd", k, d); inside = self.op(SB, "OpULessThan", j, m)
            other = self.op(SU32, "OpISub", j, m)
        else:
            inside = self.op(SB, "OpULessThanEqual", d, k); j = self.op(SU32, "OpISub", k, d)
            other = self.op(SU32, "OpISub", self.op(SU32, "OpIAdd", k, m), d)
        src_d = self.op(SU32, "OpIAdd", base, j); src_f = self.op(SU32, "OpIAdd", base, other)
        if self.tile_collective_width:
            group_base = self.op(SU32, "OpISub", self.tile_local_index, lane)

            def exchange(value, if_inside, if_outside):
                source = self.op(SU32, "OpSelect", inside, if_inside, if_outside)
                # Keep an out-of-range delta within its scratch region.
                source = self.op(SU32, "OpBitwiseAnd", source, self.u32(31))
                return self.tile_exchange(st, value, self.op(SU32, "OpIAdd", group_base, source))

            vd = exchange(self.val(a[0]), src_d, lane)
            vf = exchange(self.val(a[1]), lane, src_f)
        else:
            vd = self.op(st, "OpGroupNonUniformShuffle", self.u32(3), self.val(a[0]),
                         self.op(SU32, "OpSelect", inside, src_d, lane))
            vf = self.op(st, "OpGroupNonUniformShuffle", self.u32(3), self.val(a[1]),
                         self.op(SU32, "OpSelect", inside, lane, src_f))
        sel = inside if st[0] != "vec" else self.op(("vec", st[1], SB), "OpCompositeConstruct", *[inside] * st[1])
        self.vals[i.res] = self.op(st, "OpSelect", sel, vd, vf)

    def quad(self, i, c):
        """Lower reductions and shuffles within a four-lane quad."""
        if self.tile_collective_width:
            # XOR bits 0 and 1 change the X and Y coordinates within a 2x2 quad.
            mask = i.args[1][3] & 3
            x, y = self.tile_local_xy
            x = self.op(SU32, "OpBitwiseXor", x, self.u32(mask & 1))
            y = self.op(SU32, "OpBitwiseXor", y, self.u32(mask >> 1))
            row = self.op(SU32, "OpIMul", y, self.wg_size()[0][0])
            peer = self.op(SU32, "OpIAdd", row, x)
            self.vals[i.res] = self.tile_exchange(self.sty(i.ty), self.val(i.args[0]), peer)
            return
        reductions = {
            "air.quad_any": (SB, "OpLogicalOr"),
            "air.quad_all": (SB, "OpLogicalAnd"),
            "air.quad_or.u.i32": (SU32, "OpBitwiseOr"),
        }
        if c in reductions:
            st, operation = reductions[c]
            if (self.sty(i.ty) != st or len(i.args) != 1
                    or self.sty(i.extra["argty"][0]) != st):
                raise Unsupported(f"call {c} has an invalid signature")
            self.s.caps.update(("GroupNonUniform", "GroupNonUniformQuad"))
            scope = self.u32(3)
            result = self.val(i.args[0])
            # Swap horizontally, then exchange the row reductions vertically. Quad swaps include fragment helpers.
            for direction in (0, 1):
                swapped = self.op(st, "OpGroupNonUniformQuadSwap", scope, result, self.u32(direction))
                result = self.op(st, operation, result, swapped)
            self.vals[i.res] = result
            return

        # Up and down shuffles keep the original value when the source leaves the quad.
        m = re.fullmatch(r"air\.quad_([a-z_]+)\.(?:([su])\.)?(.+)", c)
        if not m or m.group(1) not in ("shuffle", "shuffle_xor", "shuffle_down", "shuffle_up", "broadcast", "shuffle_rotate_down", "shuffle_rotate_up"): raise Unsupported(f"call {c}")
        what = m.group(1); s = self.s; args = i.args; st = self.sty(i.ty)
        s.caps.update(("GroupNonUniform", "GroupNonUniformShuffle"))
        lane = self.op(SU32, "OpLoad", self.builtin("SubgroupLocalInvocationId", SU32))
        d = self.val(args[1]); dt = self.sty(i.extra["argty"][1])
        if dt != SU32: d = self.op(SU32, "OpUConvert", d)
        three = self.u32(3); q = self.op(SU32, "OpBitwiseAnd", lane, three); base = self.op(SU32, "OpISub", lane, q)
        if what in ("shuffle", "broadcast"): src = self.op(SU32, "OpIAdd", base, self.op(SU32, "OpBitwiseAnd", d, three))
        elif what == "shuffle_xor": src = self.op(SU32, "OpBitwiseXor", lane, self.op(SU32, "OpBitwiseAnd", d, three))
        elif what == "shuffle_down":
            t = self.op(SU32, "OpIAdd", q, d)
            src = self.op(SU32, "OpSelect", self.op(SB, "OpULessThan", t, self.u32(4)), self.op(SU32, "OpIAdd", base, t), lane)
        elif what == "shuffle_up":
            src = self.op(SU32, "OpSelect", self.op(SB, "OpULessThanEqual", d, q), self.op(SU32, "OpISub", lane, d), lane)
        elif what == "shuffle_rotate_down": src = self.op(SU32, "OpIAdd", base, self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpIAdd", q, d), three))
        else: src = self.op(SU32, "OpIAdd", base, self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpISub", q, d), three))
        self.vals[i.res] = self.op(st, "OpGroupNonUniformShuffle", self.u32(3), self.val(args[0]), src)

    # ---- simdgroup_matrix -------------------------------------------------------------------------------------------------------------------------------------------------
    # AIR gives an 8x8 simdgroup matrix the LLVM type <64 x T>, of which a thread sees elements 0 and 1 (thread_elements()); the four intrinsics (init_filled, load, store,
    # multiply_accumulate) work on the whole matrix across the 32 threads of a simdgroup. Here every thread holds the whole matrix (64 values, row-major) as an array, so
    # filling, loading and multiplying need no communication and run on any subgroup size; a store writes only the thread's own two elements, as Apple's does. Writing a
    # thread's elements (insertelement, shufflevector) changes that thread's copy only, so before such a value is used whole the copies are made equal again: through
    # subgroup shuffles (MAT_SYNC "shuffle", needs 32-wide subgroups) or through threadgroup memory and barriers (MAT_SYNC "scratch", for lavapipe's 8-wide subgroups).
    @staticmethod
    def is_mat(t): return t is not None and t[0] == "vec" and t[1] == 64

    def in_prologue(self, fn):
        saved = self.cur; self.cur = self.blocks["prologue"]
        try: return fn()
        finally: self.cur = saved

    def mat_lane(self):
        """(lane in the simdgroup, index in the row-major matrix of own element 0 and of own element 1), computed once in the prologue."""
        if hasattr(self, "_mat_lane"): return self._mat_lane
        def make():
            lii = self.op(SU32, "OpLoad", self.builtin("LocalInvocationIndex", SU32))
            lane = self.op(SU32, "OpBitwiseAnd", lii, self.u32(31))
            tab = self.s.composite(("array", 32, SU32), [self.u32(MAT_OWN[l][0]) for l in range(32)])
            tv = self.s.var("Private", ("array", 32, SU32), "matown", tab)
            e0 = self.op(SU32, "OpLoad", self.op(("ptr", "Private", SU32), "OpAccessChain", tv, lane))
            e1 = self.op(SU32, "OpIAdd", e0, self.u32(MAT_OWN[0][1] - MAT_OWN[0][0]))
            return lii, lane, e0, e1
        self._mat_lane = self.in_prologue(make)
        return self._mat_lane

    def mat_scratch_var(self, et):
        key = ("matvar", et)
        if key not in self.s.consts:
            self.s.consts[key] = self.in_prologue(lambda: self.fvar(("array", 64, et), "mat"))
        return self.s.consts[key]

    def mat_own(self, m, et, k):
        """Own element k (0 or 1) of the matrix value m."""
        v = self.mat_scratch_var(et); self.e(f"OpStore {v} {m}")
        return self.op(et, "OpLoad", self.op(("ptr", "Function", et), "OpAccessChain", v, self.mat_lane()[2 + k]))

    def mat_set_own(self, m, et, k, x):
        v = self.mat_scratch_var(et); self.e(f"OpStore {v} {m}")
        self.e(f"OpStore {self.op(('ptr', 'Function', et), 'OpAccessChain', v, self.mat_lane()[2 + k])} {x}")
        return self.op(("array", 64, et), "OpLoad", v)

    def mat_sync(self, m, et):
        """Every thread's copy of the matrix, rebuilt from the two elements each thread owns."""
        own = [self.mat_own(m, et, 0), self.mat_own(m, et, 1)]
        s = self.s; at = ("array", 64, et)
        if MAT_SYNC == "shuffle":
            s.caps.add("GroupNonUniformShuffle")
            lii, lane, _, _ = self.mat_lane()
            if not hasattr(self, "_mat_base"):
                def base():
                    s.caps.add("GroupNonUniform")
                    sg = self.op(SU32, "OpLoad", self.builtin("SubgroupLocalInvocationId", SU32))
                    return self.op(SU32, "OpISub", sg, lane)
                self._mat_base = self.in_prologue(base)
            parts = []
            for j in range(64):
                l, k = MAT_OWNER[j]
                parts.append(self.op(et, "OpGroupNonUniformShuffle", self.u32(3), own[k], self.op(SU32, "OpIAdd", self._mat_base, self.u32(l))))
            return self.op(at, "OpCompositeConstruct", *parts)
        # Scratch uses a separate workgroup array of 64 words per simdgroup.
        lii, lane, e0, e1 = self.mat_lane()
        if not hasattr(self, "_mat_tg"):
            words_per_simdgroup = 64
            self.matrix_scratch_bytes_per_simdgroup += words_per_simdgroup * 4
            def mk():
                wx, wy, wz = self.wg_size()[0]
                n = s.id("matn"); s.decl.append(f"{n} = OpSpecConstantOp {s.t(SU32)} IMul {wx} {wy}")
                n2 = s.id("matn"); s.decl.append(f"{n2} = OpSpecConstantOp {s.t(SU32)} IMul {n} {wz}")
                n3 = s.id("matn"); s.decl.append(f"{n3} = OpSpecConstantOp {s.t(SU32)} IAdd {n2} {self.u32(31)}")
                n4 = s.id("matn"); s.decl.append(f"{n4} = OpSpecConstantOp {s.t(SU32)} UDiv {n3} {self.u32(32)}")
                n5 = s.id("matn"); s.decl.append(f"{n5} = OpSpecConstantOp {s.t(SU32)} IMul {n4} {self.u32(words_per_simdgroup)}")
                return s.var("Workgroup", ("array", n5, SU32), "matsg")
            self._mat_tg = mk()
            self._mat_sgbase = self.in_prologue(lambda: self.op(SU32, "OpIMul", self.op(SU32, "OpShiftRightLogical", lii, self.u32(5)), self.u32(64)))
        def word(x): return x if et == SU32 else self.op(SU32, "OpBitcast", x) if et == SF32 else self.op(SU32, "OpUConvert", self.op(("int", 16), "OpBitcast", x))
        def unword(w): return w if et == SU32 else self.op(et, "OpBitcast", w) if et == SF32 else self.op(et, "OpBitcast", self.op(("int", 16), "OpUConvert", w))
        bar = f"OpControlBarrier {self.u32(2)} {self.u32(2)} {self.u32(0x108)}"
        ptr = lambda ix: self.op(("ptr", "Workgroup", SU32), "OpAccessChain", self._mat_tg, self.op(SU32, "OpIAdd", self._mat_sgbase, ix))
        self.e(bar)
        self.e(f"OpStore {ptr(e0)} {word(own[0])}"); self.e(f"OpStore {ptr(e1)} {word(own[1])}")
        self.e(bar)
        parts = [unword(self.op(SU32, "OpLoad", ptr(self.u32(j)))) for j in range(64)]
        self.e(bar)
        return self.op(at, "OpCompositeConstruct", *parts)

    def local_users(self):
        uses = getattr(self, "_uses", None)
        if uses is None:
            uses = self._uses = collections.defaultdict(list)
            def record(value, user):
                if isinstance(value, tuple) and len(value) == 2 and value[0] == "local":
                    uses[value[1]].append(user)
                elif isinstance(value, (list, tuple)):
                    for item in value:
                        record(item, user)
                elif isinstance(value, dict):
                    for item in value.values():
                        record(item, user)
            for _, insts in self.f.blocks:
                for i in insts:
                    if i.res is not None:
                        uses.setdefault(i.res, [])
                    record(i.args, i)
                    record(i.extra, i)
        return uses

    def mat_users_whole(self, res):
        """True when a user needs the whole matrix."""
        for x in self.local_users().get(res, ()):
            if x.op in ("insertelement", "extractelement"): continue
            if x.op == "shufflevector" and not self.is_mat(x.ty): continue
            if x.op == "shufflevector":
                # a shuffle that only moves thread elements keeps the copy partial; it is synced itself where needed
                continue
            return True
        return False

    def vector_index(self, operand, ty):
        index = self.val(operand)
        if ty == I1:
            # SPIR-V dynamic vector indices require an integer scalar.
            return self.op(SU32, "OpSelect", index, self.u32(1), self.u32(0))
        return index

    def mat_vector_op(self, i):
        """insertelement, extractelement and shufflevector that touch a matrix's thread elements."""
        op = i.op
        if op == "extractelement":
            et = self.sty(i.ty); idx = i.args[1]
            if idx[0] != "const" or idx[3] not in (0, 1): raise Unsupported("matrix element beyond thread_elements")
            self.vals[i.res] = self.mat_own(self.val(i.args[0]), et, idx[3]); return
        st = self.sty(i.ty); et = st[2]
        if op == "shufflevector" and not self.is_mat(i.ty):     # thread_elements() read as a vector
            a, b = i.args; n0 = i.extra["src"][1]
            if any(m >= n0 for m in i.extra["mask"]) or max(i.extra["mask"]) > 1: raise Unsupported("matrix shuffle beyond thread_elements")
            own = [self.mat_own(self.val(a), et, k) for k in (0, 1)]
            self.vals[i.res] = self.op(st, "OpCompositeConstruct", *[own[max(m, 0)] for m in i.extra["mask"]]); return
        if op == "insertelement":
            idx = i.args[2]
            if idx[0] != "const" or idx[3] not in (0, 1): raise Unsupported("matrix element beyond thread_elements")
            r = self.mat_set_own(self.val(i.args[0]), et, idx[3], self.val(i.args[1]))
        else:
            a, b = i.args; ta = tb = i.extra["src"]
            n0 = ta[1]
            mask = i.extra["mask"]
            def src(j):   # LLVM element j of the concatenated operands
                op_, t_, jj = (a, ta, j) if j < n0 else (b, tb, j - n0)
                if self.is_mat(t_):
                    if jj > 1: return None
                    return self.mat_own(self.val(op_), et, jj)
                return self.op(et, "OpCompositeExtract", self.val(op_), str(jj))
            # the matrix operand that supplies elements 2..63 (or none: an undefined rest)
            rest = None
            for j in range(2, 64):
                if mask[j] >= 0:
                    op_, t_, jj = (a, ta, mask[j]) if mask[j] < n0 else (b, tb, mask[j] - n0)
                    if not self.is_mat(t_) or jj != j: raise Unsupported("matrix shuffle that moves elements beyond thread_elements")
                    rest = op_; break
            r = self.val(rest) if rest is not None else self.s.undef(st)
            for k in (0, 1):
                if mask[k] >= 0:
                    x = src(mask[k])
                    if x is not None: r = self.mat_set_own(r, et, k, x)
        if self.mat_users_whole(i.res): r = self.mat_sync(r, et)
        self.vals[i.res] = r

    def mat_addr(self, kind, base, es, args):
        """The address of matrix element (r, c), 64-bit for device memory and a 32-bit offset otherwise. AIR has two forms of the arguments after the pointer (measured by fx617.metal):
        before Metal 4 (elements per row, origin x y, transpose): elements (o.y * n + o.x) + r * n + c, with r and c swapped when transposed, so the origin is in source coordinates;
        from Metal 4 (extent, steps, origin): (o.x + c) * s.x + (o.y + r) * s.y. """
        wide = kind == "addr64"; it = SU64 if wide else SU32
        cv = lambda v: self.s.c(it, v)
        def narrow(x): return x if wide else self.op(SU32, "OpUConvert", x)
        def pair(v):
            vv = self.val(v)
            return [narrow(self.op(SU64, "OpCompositeExtract", vv, str(q))) for q in (0, 1)]
        if len(args) != 3: raise Unsupported("simdgroup_matrix load or store arguments")
        bb = self.val(base)
        mul = lambda a, b: self.op(it, "OpIMul", a, b); add = lambda a, b: self.op(it, "OpIAdd", a, b)
        if args[2][1] == ("int", 1) or (args[2][0] == "const" and args[2][1] == ("int", 1)):
            if args[2][0] != "const": raise Unsupported("simdgroup_matrix transpose that is not a constant")
            n = narrow(self.val(args[0])); ox, oy = pair(args[1]); tr = bool(args[2][3])
            start = add(mul(oy, n), ox); rstep, cstep = (cv(1), n) if tr else (n, cv(1))
        else:
            sx, sy = pair(args[1]); ox, oy = pair(args[2])
            start = add(mul(ox, sx), mul(oy, sy)); rstep, cstep = sy, sx
        return lambda r, cc: add(bb, mul(add(start, add(mul(r, rstep), mul(cc, cstep))), cv(es)))

    def matrix(self, i, c):
        m = re.fullmatch(r"air\.simdgroup_matrix_8x8_([a-z_]+)\.(.+)", c)
        if not m: raise Unsupported(f"call {c}")
        what = m.group(1); args = i.args; s = self.s
        if self.stage != "kernel": raise Unsupported("simdgroup_matrix outside a kernel")
        if what == "init_filled":
            st = self.sty(i.ty); x = self.val(args[0])
            self.vals[i.res] = self.op(st, "OpCompositeConstruct", *([x] * 64)); return
        if what == "init_diag":     # simdgroup_matrix(x): x on the diagonal, zero elsewhere
            st = self.sty(i.ty); x = self.val(args[0]); z = s.c(st[2], 0.0)
            self.vals[i.res] = self.op(st, "OpCompositeConstruct", *[x if j % 9 == 0 else z for j in range(64)]); return
        if what == "load":
            st = self.sty(i.ty); et = st[2]; kind = self.kind_of(args[0]); lt = i.ty[2]
            es = size_align(lt)[0]; it = SU64 if kind == "addr64" else SU32
            addr = self.mat_addr(kind, args[0], es, args[1:])
            parts = [self.mem_load(kind, addr(s.c(it, r), s.c(it, cc)), lt, es) for r in range(8) for cc in range(8)]
            self.vals[i.res] = self.op(st, "OpCompositeConstruct", *parts); return
        if what == "store":
            mt = i.extra["argty"][0]; st = self.sty(mt); et = st[2]; kind = self.kind_of(args[1]); lt = mt[2]
            es = size_align(lt)[0]; mv = self.val(args[0])
            it = SU64 if kind == "addr64" else SU32
            addr = self.mat_addr(kind, args[1], es, args[2:])
            for k, e in enumerate(self.mat_lane()[2:]):
                r = self.op(SU32, "OpShiftRightLogical", e, self.u32(3)); cc = self.op(SU32, "OpBitwiseAnd", e, self.u32(7))
                if it == SU64: r, cc = self.op(SU64, "OpUConvert", r), self.op(SU64, "OpUConvert", cc)
                self.mem_store(kind, addr(r, cc), lt, self.mat_own(mv, et, k), es)
            return
        if what == "multiply_accumulate":
            at, bt, ct = i.extra["argty"]
            if MMA_ORDER == "coopmat" and self.sty(at)[2] == self.sty(bt)[2] == F16 and self.sty(ct)[2] in (F16, SF32) and self.sty(i.ty)[2] in (F16, SF32):
                self.vals[i.res] = self.mma_coop(*[self.val(x) for x in args], self.sty(ct)[2], self.sty(i.ty)[2]); return
            fid = self.mma_fn(self.sty(at)[2], self.sty(bt)[2], self.sty(ct)[2], self.sty(i.ty)[2])
            self.vals[i.res] = self.op(self.sty(i.ty), "OpFunctionCall", fid, *[self.val(x) for x in args]); return
        raise Unsupported(f"call {c}")

    def mma_coop(self, a, b, c, ce, de):
        """d = a * b + c with half a and b as one cooperative-matrix multiply-add (INIX_AIR_MMA=coopmat). Each simdgroup has a scratch area in threadgroup memory: A and B
        as 16x16 halves and C as 16x16 floats, row-major, zero outside the 8x8 corner (the prologue clears them). Lane l writes elements 2l and 2l + 1 of a, b and c (every
        lane holds the whole matrices), the subgroup loads the three tiles, multiplies, stores D over C, and every lane reads the 8x8 corner back. The zero padding adds
        only exact zero products, but the tile's own order and rounding of the sum are the hardware's."""
        s = self.s; F16t = F16
        if not hasattr(self, "_coop"):
            halves_per_simdgroup, floats_per_simdgroup = 512, 256
            self.matrix_scratch_bytes_per_simdgroup += halves_per_simdgroup * 2 + floats_per_simdgroup * 4
            def mk():
                s.caps.add("GroupNonUniform")
                wx, wy, wz = self.wg_size()[0]
                n = s.id("cmn"); s.decl.append(f"{n} = OpSpecConstantOp {s.t(SU32)} IMul {wx} {wy}")
                n2 = s.id("cmn"); s.decl.append(f"{n2} = OpSpecConstantOp {s.t(SU32)} IMul {n} {wz}")
                n3 = s.id("cmn"); s.decl.append(f"{n3} = OpSpecConstantOp {s.t(SU32)} IAdd {n2} {self.u32(31)}")
                n4 = s.id("cmn"); s.decl.append(f"{n4} = OpSpecConstantOp {s.t(SU32)} UDiv {n3} {self.u32(32)}")
                nh = s.id("cmn"); s.decl.append(f"{nh} = OpSpecConstantOp {s.t(SU32)} IMul {n4} {self.u32(halves_per_simdgroup)}")
                nf = s.id("cmn"); s.decl.append(f"{nf} = OpSpecConstantOp {s.t(SU32)} IMul {n4} {self.u32(floats_per_simdgroup)}")
                vh = s.var("Workgroup", ("array", nh, F16t), "cmh"); vf = s.var("Workgroup", ("array", nf, SF32), "cmf")
                sgid = self.op(SU32, "OpLoad", self.builtin("SubgroupId", SU32))
                sl = self.op(SU32, "OpLoad", self.builtin("SubgroupLocalInvocationId", SU32))
                bh = self.op(SU32, "OpIMul", sgid, self.u32(512)); bf = self.op(SU32, "OpIMul", sgid, self.u32(256))
                z16, z32 = s.c(F16t, 0.0), s.c(SF32, 0.0)
                for t in range(8):
                    ix = self.op(SU32, "OpIAdd", sl, self.u32(32 * t))
                    for base, off, v, z, et in ((bh, 0, vh, z16, F16t), (bh, 256, vh, z16, F16t), (bf, 0, vf, z32, SF32)):
                        j = self.op(SU32, "OpIAdd", base, self.op(SU32, "OpIAdd", ix, self.u32(off)) if off else ix)
                        self.e(f"OpStore {self.op(('ptr', 'Workgroup', et), 'OpAccessChain', v, j)} {z}")
                # the two elements this lane writes, as row-major indices into the 8x8 matrix and into the 16x16 tile
                e0 = self.op(SU32, "OpIMul", sl, self.u32(2)); e1 = self.op(SU32, "OpIAdd", e0, self.u32(1))
                def tile(e): return self.op(SU32, "OpIAdd", self.op(SU32, "OpShiftLeftLogical", self.op(SU32, "OpShiftRightLogical", e, self.u32(3)), self.u32(4)),
                                            self.op(SU32, "OpBitwiseAnd", e, self.u32(7)))
                return vh, vf, bh, bf, (e0, e1), (tile(e0), tile(e1))
            self._coop = self.in_prologue(mk)
            self.in_prologue(lambda: self.e(f"OpControlBarrier {self.u32(3)} {self.u32(3)} {self.u32(0x108)}"))
        vh, vf, bh, bf, es, ts = self._coop
        bar = f"OpControlBarrier {self.u32(3)} {self.u32(3)} {self.u32(0x108)}"
        def elem(m, et, e):
            v = self.mat_scratch_var(et); self.e(f"OpStore {v} {m}")
            return self.op(et, "OpLoad", self.op(("ptr", "Function", et), "OpAccessChain", v, e))
        def put(v, base, off, et, idx, x):
            j = self.op(SU32, "OpIAdd", base, self.op(SU32, "OpIAdd", idx, self.u32(off)) if off else idx)
            self.e(f"OpStore {self.op(('ptr', 'Workgroup', et), 'OpAccessChain', v, j)} {x}")
        for k in (0, 1):
            put(vh, bh, 0, F16t, ts[k], elem(a, F16t, es[k])); put(vh, bh, 256, F16t, ts[k], elem(b, F16t, es[k]))
            cv = elem(c, ce, es[k]); put(vf, bf, 0, SF32, ts[k], cv if ce == SF32 else self.op(SF32, "OpFConvert", cv))
        self.e(bar)
        tA, tB, tC = s.t(("coopmat", F16t, 0)), s.t(("coopmat", F16t, 1)), s.t(("coopmat", SF32, 2))
        rm, st = self.u32(0), self.u32(16)
        def at(v, base, off, et): return self.op(("ptr", "Workgroup", et), "OpAccessChain", v, self.op(SU32, "OpIAdd", base, self.u32(off)) if off else base)
        pA, pB, pC = at(vh, bh, 0, F16t), at(vh, bh, 256, F16t), at(vf, bf, 0, SF32)
        mA, mB, mC, mD = s.id("cma"), s.id("cmb"), s.id("cmc"), s.id("cmd")
        self.e(f"{mA} = OpCooperativeMatrixLoadKHR {tA} {pA} {rm} {st}"); self.e(f"{mB} = OpCooperativeMatrixLoadKHR {tB} {pB} {rm} {st}")
        self.e(f"{mC} = OpCooperativeMatrixLoadKHR {tC} {pC} {rm} {st}")
        self.e(f"{mD} = OpCooperativeMatrixMulAddKHR {tC} {mA} {mB} {mC}")
        self.e(f"OpCooperativeMatrixStoreKHR {pC} {mD} {rm} {st}")
        self.e(bar)
        parts = []
        for r in range(8):
            for q in range(8):
                x = self.op(SF32, "OpLoad", at(vf, bf, r * 16 + q, SF32))
                parts.append(x if de == SF32 else self.op(de, "OpFConvert", x))
        self.e(bar)
        return self.op(("array", 64, de), "OpCompositeConstruct", *parts)

    def mma_fn(self, ae, be, ce, de):
        """d = a * b + c on whole 8x8 matrices, as a helper function. Each element: Apple's order, measured by fx617.metal (see MMA_ORDER)."""
        key = ("mma", ae, be, ce, de)
        if key in self.s.consts: return self.s.consts[key]
        s = self.s
        A, B, C, D = (("array", 64, e) for e in (ae, be, ce, de))
        fid = s.id("mma"); ft = s.t(("fn", D, (A, B, C)))
        pa, pb, pc = s.id("ma"), s.id("mb"), s.id("mc")
        saved = self.cur; blk = Block("mma"); self.cur = blk
        def el(p, t, e, j):
            x = self.op(e, "OpCompositeExtract", p, str(j))
            return x if e == SF32 else self.op(SF32, "OpFConvert", x)
        a = [el(pa, A, ae, j) for j in range(64)]; b = [el(pb, B, be, j) for j in range(64)]; cc = [el(pc, C, ce, j) for j in range(64)]
        out = []
        for r in range(8):
            for q in range(8):
                if MMA_ORDER == "chain":         # c + a0*b0, then + a1*b1, ... each fused
                    acc = cc[r * 8 + q]
                    for k in range(8): acc = self.fused(SF32, a[r * 8 + k], b[k * 8 + q], acc)
                else:                             # "dot": the fused dot product of the row and column, then + c
                    acc = self.op(SF32, "OpFMul", a[r * 8], b[q]); s.annot.append(f"OpDecorate {acc} NoContraction")
                    for k in range(1, 8): acc = self.fused(SF32, a[r * 8 + k], b[k * 8 + q], acc)
                    acc = self.op(SF32, "OpFAdd", acc, cc[r * 8 + q]); s.annot.append(f"OpDecorate {acc} NoContraction")
                out.append(acc if de == SF32 else self.op(de, "OpFConvert", acc))
        res = self.op(D, "OpCompositeConstruct", *out)
        self.cur = saved
        lab = s.id("L")
        s.func_text_ctor = getattr(s, "func_text_ctor", [])
        s.func_text_ctor += [f"{fid} = OpFunction {s.t(D)} None {ft}", f"{pa} = OpFunctionParameter {s.t(A)}", f"{pb} = OpFunctionParameter {s.t(B)}",
                             f"{pc} = OpFunctionParameter {s.t(C)}", f"{lab} = OpLabel"] + blk.code + [f"OpReturnValue {res}", "OpFunctionEnd"]
        s.consts[key] = fid
        return fid

    def atomic(self, i, c):
        """air.atomic.<global|local>.<op>[.<s|u>].<i32|f32>(ptr, value..., order, scope, volatile) and the system_coherent load, store and fence of MLX's fences."""
        args = i.args
        if c == "air.atomic.fence":
            self.e(f"OpMemoryBarrier {self.u32(1)} {self.u32(0x48 | 0x100)}"); return
        if c.startswith("air.load.system_coherent"):
            p = args[0]; self.vals[i.res] = self.mem_load(self.kind_of(p), self.val(p), i.ty, 4); return
        if c.startswith("air.store.system_coherent"):
            p = args[1]; self.mem_store(self.kind_of(p), self.val(p), i.extra["argty"][0], self.val(args[0]), 4); return
        m = re.fullmatch(r"air\.atomic\.(global|local)\.([a-z_.]+?)(?:\.([su]))?\.(i32|f32|u32|s32)", c)
        if not m: raise Unsupported(f"call {c}")
        _, what, sign, ty = m.groups()
        if not self.discarded:
            self.atomic_access(i, c, what, sign, ty)
            return
        # The result of an atomic access in a discarded invocation is undefined.
        result = self.fvar(self.sty(i.ty), "atomic_result") if i.res is not None else None
        if result: self.e(f"OpStore {result} {self.s.undef(self.sty(i.ty))}")
        with self.guard_write(self.active_invocation()):
            self.atomic_access(i, c, what, sign, ty)
            if result: self.e(f"OpStore {result} {self.vals[i.res]}")
        if result: self.vals[i.res] = self.op(self.sty(i.ty), "OpLoad", result)

    def atomic_access(self, i, c, what, sign, ty):
        args = i.args
        p = args[0]; kind = self.kind_of(p)
        if ty == "f32" and what not in ("load", "store", "xchg"): raise Unsupported(f"call {c}")
        mem = 0x40 | 0x100   # uniform and workgroup memory: AIR's orders are relaxed or seq_cst; acquire on loads, release on stores, both on the rest
        sem = self.u32(0x8 | mem); scope = self.u32(1)
        if kind == "addr64":
            ptr = self.op(("ptr", "PhysicalStorageBuffer", SU32), "OpConvertUToPtr", self.contain(self.val(p)))
        elif kind == "threadgroup":
            ptr = self.word_ptr(kind, self.op(SU32, "OpShiftRightLogical", self.val(p), self.u32(2))); scope = self.u32(2)
        else: raise Unsupported(f"atomic on {kind} memory")
        tou = lambda v, t: v if self.sty(t) == SU32 else self.op(SU32, "OpBitcast", v)
        back = lambda v: v if self.sty(i.ty) == SU32 else self.op(self.sty(i.ty), "OpBitcast", v)
        if what == "load":
            self.vals[i.res] = back(self.op(SU32, "OpAtomicLoad", ptr, scope, self.u32(0x2 | mem))); return
        if kind == "addr64":
            self.note_vertex_storage_write()
        if what == "store":
            self.e(f"OpAtomicStore {ptr} {scope} {self.u32(0x4 | mem)} {tou(self.val(args[1]), i.extra['argty'][1])}"); return
        if what.startswith("cmpxchg"):   # (ptr, expected pointer, desired, ...): returns the old value and writes it to the expected slot, in both outcomes
            ep = args[1]; ek = self.kind_of(ep); et = i.extra["argty"][2]
            exp = self.mem_load(ek, self.val(ep), et, 4)
            old = self.op(SU32, "OpAtomicCompareExchange", ptr, scope, sem, self.u32(0x2 | mem), tou(self.val(args[2]), et), tou(exp, et))
            self.mem_store(ek, self.val(ep), et, back(old), 4); self.vals[i.res] = back(old); return
        name = {"xchg": "OpAtomicExchange", "add": "OpAtomicIAdd", "sub": "OpAtomicISub", "and": "OpAtomicAnd", "or": "OpAtomicOr", "xor": "OpAtomicXor",
                "max": "OpAtomicSMax" if sign == "s" else "OpAtomicUMax", "min": "OpAtomicSMin" if sign == "s" else "OpAtomicUMin"}.get(what)
        if name is None: raise Unsupported(f"call {c}")
        self.vals[i.res] = back(self.op(SU32, name, ptr, scope, sem, tou(self.val(args[1]), i.extra["argty"][1])))

    def dot(self, et, a, b, n):
        """dot as Apple's GPU computes it (measured on GPUImage3's luminance shader): x*x, then a fused multiply-add per further component, in order."""
        ax = [self.op(et, "OpCompositeExtract", a, str(k)) for k in range(n)]; bx = [self.op(et, "OpCompositeExtract", b, str(k)) for k in range(n)]
        r = self.op(et, "OpFMul", ax[0], bx[0]); self.s.annot.append(f"OpDecorate {r} NoContraction")
        for k in range(1, n): r = self.fused(et, ax[k], bx[k], r)
        return r

    def fc_defined(self, gname):
        """is_function_constant_defined(c): a specialisation constant the runtime sets for every constant it has a value for."""
        if gname not in self.fc: raise Unsupported(f"is_function_constant_defined of @{gname}, not a function constant")
        ix, nm, ty = self.fc[gname]
        self.fc_value(gname, None)    # declares the constant, so the runtime lists it
        key = ("fcdef", ix, ty)
        if key not in self.s.consts:
            i = self.s.id("fcdef"); self.s.decl.append(f"{i} = OpSpecConstantFalse {self.s.t(SB)}"); self.s.annot.append(f"OpDecorate {i} SpecId {SPEC_FCDEF + ix}")
            self.s.consts[key] = i
        return self.s.consts[key]

    def fc_value(self, gname, t):
        ix, nm, ty = self.fc[gname]
        key = ("fc", ix, ty)
        if key not in self.s.consts:
            if ix >= 0x4000: raise Unsupported(f"function constant index {ix}")   # SPEC_FCDEF + index and SPEC_FCVEC + 4*index + k stay apart below 0x4000
            st = {"bool": SB, "float": SF32, "int": SU32, "uint": SU32, "half": ("float", 16), "short": ("int", 16), "ushort": ("int", 16), "char": SU32, "uchar": SU32,
                  # The runtime passes small vectors in one 32-bit word.
                  "short2": SU32, "ushort2": SU32, "char4": SU32, "uchar4": SU32, "uchar2": SU32}.get(ty)
            if ty == "uint4":    # four specialisation constants joined by a composite: word 0 under the Metal index, words 1-3 under SPEC_FCVEC
                words = []
                for k in range(4):
                    w = self.s.id("fcw"); self.s.decl.append(f"{w} = OpSpecConstant {self.s.t(SU32)} 0")
                    self.s.annot.append(f"OpDecorate {w} SpecId {ix if k == 0 else SPEC_FCVEC + 4 * ix + k}"); words.append(w)
                st = ("vec", 4, SU32); i = self.s.id("fc"); self.s.decl.append(f"{i} = OpSpecConstantComposite {self.s.t(st)} {' '.join(words)}")
            else:
                if st is None: raise Unsupported(f"function constant type {ty}")
                i = self.s.id("fc")
                if st == SB: self.s.decl.append(f"{i} = OpSpecConstantFalse {self.s.t(SB)}")
                else: self.s.decl.append(f"{i} = OpSpecConstant {self.s.t(st)} 0")
                self.s.annot.append(f"OpDecorate {i} SpecId {ix}")
            self.s.consts[key] = (i, st)
            self.refl.append(f"constant {ix} {ty} {nm}")
        i, st = self.s.consts[key]
        if t is None: return i
        want = self.sty(t)
        # The runtime supplies a four-byte specialization value for each constant.
        if ty in ("char", "uchar"):
            if want == ("int", 8): return self.op(want, "OpUConvert", i)
            raise Unsupported(f"function constant {nm} read as {t}")
        if ty == "uchar2":
            byte = ("int", 8)
            if want != ("vec", 2, byte): raise Unsupported(f"function constant {nm} read as {t}")
            lo = self.op(byte, "OpUConvert", i)
            hi = self.op(byte, "OpUConvert", self.op(SU32, "OpShiftRightLogical", i, self.u32(8)))
            return self.op(want, "OpCompositeConstruct", lo, hi)
        if st == want: return i
        if st == SB: return self.op(want, "OpSelect", i, self.s.c(want, 1), self.s.c(want, 0))
        if ty in ("short2", "ushort2", "char4", "uchar4") and want[0] == "vec": return self.op(want, "OpBitcast", i)
        raise Unsupported(f"function constant {nm} read as {t}")

    def cast(self, i):
        op, src, dt = i.op, i.extra["src"], i.ty
        a = self.val(i.args[0]); sst, dst = self.sty(src, self.kind_of(i.args[0])), self.sty(dt, self.kind.get(i.res))
        se = sst[2] if sst[0] == "vec" else sst
        de = dst[2] if dst[0] == "vec" else dst
        def splat(v):
            return self.s.composite(dst, [v] * dst[1]) if dst[0] == "vec" else v
        if op in ("fpext", "fptrunc") and sst == dst: self.vals[i.res] = a; return    # bfloat and float share a register type
        if op == "fpext" and se == F16 and de == SF32 and i.args[0][0] == "local":
            # 10.INIX-714 (fx714a fx_consts, float(half(x) * HALF_MAX)): a fast half product used only to widen to float is the float product of the widened
            # operands on the Mac, not rounded to half first
            defs, uses = self.def_use(); d = defs.get(i.args[0][1])
            if d is not None and d.op == "fmul" and uses.get(i.args[0][1], 0) == 1 and {"fast", "contract"} & set(d.extra.get("flags", [])):
                x, y = (self.op(dst, "OpFConvert", self.val(o)) for o in d.args)
                r = self.op(dst, "OpFMul", x, y); self.s.annot.append(f"OpDecorate {r} NoContraction"); self.vals[i.res] = r; return
        if op == "bitcast" and (self.bf_shape(src) or self.bf_shape(dt)):
            ut = ("vec", dst[1], SU32) if dst[0] == "vec" else SU32
            k = self.s.composite(ut, [self.u32(16)] * dst[1]) if dst[0] == "vec" else self.u32(16)
            if self.bf_shape(src): self.vals[i.res] = self.op(dst, "OpUConvert", self.op(ut, "OpShiftRightLogical", self.op(ut, "OpBitcast", a), k))
            else: self.vals[i.res] = self.op(dst, "OpBitcast", self.op(ut, "OpShiftLeftLogical", self.op(ut, "OpUConvert", a), k))
            return
        if op in ("zext", "sext", "uitofp", "sitofp") and se == SB:
            one = self.s.c(de, -1 if op == "sext" else 1) if de[0] == "int" else self.s.c(de, 1.0)
            zero = self.s.c(de, 0) if de[0] == "int" else self.s.c(de, 0.0)
            self.vals[i.res] = self.op(dst, "OpSelect", a, splat(one), splat(zero)); return
        if op == "trunc" and de == SB:
            one, zero = self.s.c(se, 1), self.s.c(se, 0)   # in the source type (10.INIX-717: a vector trunc to i1)
            if sst[0] == "vec": one, zero = self.s.composite(sst, [one] * sst[1]), self.s.composite(sst, [zero] * sst[1])
            self.vals[i.res] = self.op(dst, "OpINotEqual", self.op(sst, "OpBitwiseAnd", a, one), zero); return
        if op in ("bitcast", "addrspacecast", "ptrtoint", "inttoptr"):
            if op in ("bitcast", "addrspacecast") and src[0] == "ptr":
                if self.kind_of(i.args[0]) != self.kind.get(i.res): raise Unsupported("address space cast between memories")
                self.vals[i.res] = a; return
            if op == "ptrtoint":
                if self.kind_of(i.args[0]) != "addr64": raise Unsupported("ptrtoint of a word-array pointer")
                self.vals[i.res] = a if dst == SU64 else self.op(dst, "OpUConvert", a); return
            if op == "inttoptr":
                self.vals[i.res] = a if sst == SU64 else self.op(SU64, "OpUConvert", a); return
            self.vals[i.res] = a if sst == dst else self.op(dst, "OpBitcast", a); return
        name = {"zext": "OpUConvert", "sext": "OpSConvert", "trunc": "OpUConvert", "fptrunc": "OpFConvert", "fpext": "OpFConvert", "uitofp": "OpConvertUToF",
                "sitofp": "OpConvertSToF", "fptoui": "OpConvertFToU", "fptosi": "OpConvertFToS"}[op]
        if de == SB: raise Unsupported(f"{op} to i1")
        self.vals[i.res] = self.exact_cvt(dst, name, a, se)

    def exact_cvt(self, dst, name, a, src=None):
        """A conversion. A float widening is marked exact: NIR folds float(half(x)) to x when it is not (measured: GPUImage3's monochrome, whose half colour is
        used widened again, 60 bytes off the Mac and equal once the rounding stays). A narrowing is not: Apple writes a half output narrowed from a float at the
        float's value, as the fold does (measured: GPUImage3's rgbAdjustment, equal only with half(k * x) written as k * x)."""
        r = self.op(dst, name, a)
        de = dst[2] if dst[0] == "vec" else dst
        if name == "OpFConvert" and src is not None and de[1] > src[1]: self.s.annot.append(f"OpDecorate {r} NoContraction")
        return r

    def gep(self, i):
        kind = self.kind.get(i.res) or self.kind_of(i.args[0])
        indices = zip(i.extra["idxty"], i.args[1:])
        self.vals[i.res] = self.gep_value(i.args[0], i.extra["src"], indices, kind)

    def gep_value(self, ptr, t, indices, kind):
        if kind in ("fc", "mesh", "grid"): raise Unsupported(f"address arithmetic on a {kind} pointer")
        wide = kind in ("addr64", "gen")
        it = SU64 if wide else SU32
        base = self.val(ptr)
        total_const = 0; dyn = []
        for n, (ity, idx) in enumerate(indices):
            if n == 0: stride = size_align(t)[0]; nt = t
            elif t[0] == "struct":
                if idx[0] != "const": raise Unsupported("dynamic struct index")
                total_const += field_offset(t, idx[3]); t = t[1][idx[3]]; continue
            elif t[0] in ("array", "vec"): nt = t[2]; stride = size_align(nt)[0]
            else: raise Unsupported(f"gep into {t}")
            if idx[0] == "const":
                v = idx[3] if idx[2] == "int" else 0
                if v >= 1 << (ity[1] - 1): v -= 1 << ity[1]
                total_const += v * stride
            else:
                x = self.val(idx); xs = self.sty(ity)
                if xs != it: x = self.op(it, "OpSConvert" if xs[1] < it[1] else "OpUConvert", x)
                dyn.append(self.op(it, "OpIMul", x, self.s.c(it, stride)) if stride != 1 else x)
            if n > 0: t = nt
        r = base
        for x in dyn: r = self.op(it, "OpIAdd", r, x)
        if total_const: r = self.op(it, "OpIAdd", r, self.s.c(it, total_const))
        return r

    def rate_map(self, i):
        c = i.extra["callee"]
        coord = ("vec", 2, llparse.FLOAT)
        if i.ty != coord or tuple(i.extra["argty"]) != (coord, ("ptr", 2), ("int", 32)):
            raise Unsupported(f"invalid signature for {c}")
        xy = self.val(i.args[0])
        if os.environ.get("INIX_AIR_RATE_MAP") == "identity":
            self.vals[i.res] = xy
            return
        kind = self.kind_of(i.args[1])
        if kind not in ("addr64", "gen"):
            raise Unsupported(f"{c} requires constant buffer data")
        base, layer = map(self.val, i.args[1:])
        inverse = c.startswith("air.map_physical_to_screen_coordinates")
        v2 = ("vec", 2, SF32)
        zero = self.s.c(SF32, 0)
        result = self.fvar(v2, "mapped")
        self.e(f"OpStore {result} {self.s.composite(v2, [zero, zero])}")

        def load_word(index, ty=SU32):
            byte = self.op(SU32, "OpIMul", index, self.u32(4))
            addr = self.op(SU64, "OpIAdd", base, self.op(SU64, "OpUConvert", byte))
            return self.mem_load(kind, addr, ty, 4)

        # rate_map.h and inixmtl.h define the header and the limits.
        nonnull = self.op(SB, "OpINotEqual", base, self.u64(0))
        aligned = self.op(SB, "OpIEqual", self.op(SU64, "OpBitwiseAnd", base, self.u64(3)), self.u64(0))
        with self.guard_write(self.op(SB, "OpLogicalAnd", nonnull, aligned)):
            magic = self.op(SB, "OpIEqual", load_word(self.u32(0)), self.u32(0x31524d49))
            with self.guard_write(magic):
                layers, width, height = (load_word(self.u32(n)) for n in (1, 2, 3))
                valid = [self.op(SB, "OpULessThan", layer, layers),
                         self.op(SB, "OpULessThanEqual", layers, self.u32(2))]
                for extent in (width, height):
                    valid.extend((self.op(SB, "OpUGreaterThan", extent, self.u32(0)),
                                  self.op(SB, "OpULessThanEqual", extent, self.u32(16384))))
                inside = valid[0]
                for cond in valid[1:]:
                    inside = self.op(SB, "OpLogicalAnd", inside, cond)
                with self.guard_write(inside):
                    stride = self.op(SU32, "OpIAdd", self.op(SU32, "OpIAdd", width, height), self.u32(2))
                    horizontal = self.op(SU32, "OpIAdd", self.u32(4), self.op(SU32, "OpIMul", layer, stride))
                    vertical = self.op(SU32, "OpIAdd", horizontal, self.op(SU32, "OpIAdd", width, self.u32(1)))
                    axes = []
                    for axis, (start, extent) in enumerate(((horizontal, width), (vertical, height))):
                        x = self.op(SF32, "OpCompositeExtract", xy, str(axis))

                        def edge(index):
                            return load_word(self.op(SU32, "OpIAdd", start, index), SF32)

                        axes.append(self.rate_map_axis(x, extent, inverse, edge))
                    self.e(f"OpStore {result} {self.op(v2, 'OpCompositeConstruct', *axes)}")
        self.vals[i.res] = self.op(v2, "OpLoad", result)

    def rate_map_axis(self, x, extent, inverse, edge):
        zero = self.s.c(SF32, 0)
        if inverse:
            x = self.ext(SF32, "NClamp", [x, zero, edge(extent)])
            lo, hi = self.fvar(SU32, "rate_lo"), self.fvar(SU32, "rate_hi")
            self.e(f"OpStore {lo} {self.u32(0)}")
            self.e(f"OpStore {hi} {extent}")

            def search(_):
                lower, upper = (self.op(SU32, "OpLoad", v) for v in (lo, hi))
                mid = self.op(SU32, "OpShiftRightLogical", self.op(SU32, "OpIAdd", lower, upper), self.u32(1))
                before = self.op(SB, "OpFOrdLessThan", x, edge(mid))
                # Once adjacent, mid equals lower. Keep the upper boundary.
                split = self.op(SB, "OpLogicalAnd", before, self.op(SB, "OpUGreaterThan", mid, lower))
                self.e(f"OpStore {lo} {self.op(SU32, 'OpSelect', before, lower, mid)}")
                self.e(f"OpStore {hi} {self.op(SU32, 'OpSelect', split, mid, upper)}")

            self.counted_loop(self.u32(0), self.u32(1), self.u32(14), search)
            cell = self.op(SU32, "OpLoad", lo)
        else:
            x = self.ext(SF32, "NClamp", [x, zero, self.op(SF32, "OpConvertUToF", extent)])
            last = self.op(SU32, "OpISub", extent, self.u32(1))
            cell = self.ext(SU32, "UMin", [self.op(SU32, "OpConvertFToU", x), last])
        screen = self.op(SF32, "OpConvertUToF", cell)
        physical = edge(cell)
        width = self.op(SF32, "OpFSub", edge(self.op(SU32, "OpIAdd", cell, self.u32(1))), physical)
        if inverse:
            fraction = self.op(SF32, "OpFDiv", self.op(SF32, "OpFSub", x, physical), width)
            return self.op(SF32, "OpFAdd", screen, fraction)
        offset = self.op(SF32, "OpFMul", self.op(SF32, "OpFSub", x, screen), width)
        return self.op(SF32, "OpFAdd", physical, offset)

    # ---- calls: AIR and LLVM intrinsics ----------------------------------------------------------------------------------------------------------------------------------
    def call(self, i):
        c = i.extra["callee"]; args = i.args
        if c.startswith(("llvm.lifetime.", "llvm.assume", "llvm.experimental.noalias", "llvm.dbg.")): return
        if self.csmp_choice(i): return
        if c in ("air.map_screen_to_physical_coordinates.v2f32.p2i8.i32",
                 "air.map_physical_to_screen_coordinates.v2f32.p2i8.i32"):
            self.rate_map(i)
            return
        if i.extra.get("visible_lookup"):
            # Slot zero in the payload is a sentinel before the real entries.
            table, index = map(self.val, args)
            count = self.psb_load(self.op(SU64, "OpIAdd", table, self.u64(4)), SU32, 4)
            index_ty = self.sty(i.extra["argty"][1])
            limit = count if index_ty == SU32 else self.op(index_ty, "OpUConvert", count)
            inside = self.op(SB, "OpULessThan", index, limit)
            bounded = self.op(index_ty, "OpSelect", inside, index, self.s.c(index_ty, 0))
            bounded = bounded if index_ty == SU64 else self.op(SU64, "OpUConvert", bounded)
            offset = self.op(SU64, "OpIMul", bounded, self.u64(4))
            start = self.op(SU64, "OpSelect", inside, self.u64(12), self.u64(8))
            address = self.op(SU64, "OpIAdd", table, self.op(SU64, "OpIAdd", start, offset))
            self.vals[i.res] = self.psb_load(address, SU32, 4)
            return
        if i.extra.get("visible_invalid"):
            self.visible_table_error(self.val(args[0]))
            return
        if c.startswith("air.call_visible_function"):
            raise Unsupported(f"{c} requires linked visible functions")
        if c.startswith(VISIBLE_TABLE_LOOKUP):
            raise Unsupported("visible function table lookup requires a linked stage")
        if c.startswith("air.get_function_pointer"):   # 10.INIX-715: no visible function table is bound here (no function pointers): a null pointer
            self.vals[i.res] = self.u64(0); return
        if c.startswith("air.wg.barrier") or c.startswith("air.simdgroup.barrier"):
            flags = args[0][3] if args[0][0] == "const" else 3
            sem = 0
            if flags & 1: sem |= 0x40
            if self.implicit_tile_access and (args[0][0] != "const" or flags & 8):
                raise Unsupported("implicit tile imageblock fences require tile memory synchronisation")
            # AIR's imageblock fence becomes a Workgroup memory fence.
            if flags & 2 or (flags & 8 and self.imageblock): sem |= 0x100
            if self.tile_tg_args and (flags & 2): sem |= 0x40
            if flags & 4: sem |= 0x800
            if sem: sem |= 0x8
            simdgroup = c.startswith("air.simdgroup.barrier")
            if self.implicit_tile_access and simdgroup:
                self.implicit_tile_subgroup32 = True
            scope = 3 if simdgroup else 2
            self.e(f"OpControlBarrier {self.u32(scope)} {self.u32(scope)} {self.u32(sem)}"); return
        m = re.fullmatch(r"air\.convert\.([fsu])\.([a-z0-9]+)\.([fsu])\.([a-z0-9]+)", c)
        if m:
            dk, _, sk, _ = m.groups(); a = self.val(args[0]); dst = self.sty(i.ty)
            name = {("f", "u"): "OpConvertUToF", ("f", "s"): "OpConvertSToF", ("u", "f"): "OpConvertFToU", ("s", "f"): "OpConvertFToS", ("f", "f"): "OpFConvert",
                    ("u", "u"): "OpUConvert", ("s", "s"): "OpSConvert", ("u", "s"): "OpSConvert", ("s", "u"): "OpUConvert"}[(dk, sk)]
            if name in ("OpUConvert", "OpSConvert", "OpFConvert") and self.sty(i.extra["argty"][0]) == dst: self.vals[i.res] = a; return
            src = self.sty(i.extra["argty"][0]); se = src[2] if src[0] == "vec" else src
            if se == SB:   # bool to number: 1 or 0 (true converts to -1 only for signed integers in LLVM's sext, which AIR's convert does not use)
                de = dst[2] if dst[0] == "vec" else dst
                one, zero = (self.s.c(de, 1.0), self.s.c(de, 0.0)) if de[0] == "float" else (self.s.c(de, 1), self.s.c(de, 0))
                if dst[0] == "vec": one, zero = self.s.composite(dst, [one] * dst[1]), self.s.composite(dst, [zero] * dst[1])
                self.vals[i.res] = self.op(dst, "OpSelect", a, one, zero); return
            if (dst[2] if dst[0] == "vec" else dst) == SB:   # number to bool: not zero
                z = self.s.null(src)
                self.vals[i.res] = self.op(dst, "OpFUnordNotEqual" if se[0] == "float" else "OpINotEqual", a, z); return
            self.vals[i.res] = self.exact_cvt(dst, name, a, se); return
        if c == "air.get_read_sampler": self.vals[i.res] = self.u64(0); return
        if re.fullmatch(r"air\.get_simdgroup_size\.i(?:16|32)", c):   # 10.INIX-719: threads per simdgroup, as [[threads_per_simdgroup]]
            if self.tile_collective_width:
                v = self.u32(self.tile_collective_width)
            else:
                if self.implicit_tile_access: self.implicit_tile_subgroup32 = True
                self.s.caps.add("GroupNonUniform")
                v = self.op(SU32, "OpLoad", self.builtin("SubgroupSize", SU32))
            self.vals[i.res] = v if self.sty(i.ty) == SU32 else self.op(self.sty(i.ty), "OpUConvert", v); return
        if c.startswith(("air.load.implicit_imageblock.", "air.store.implicit_imageblock.")):
            self.implicit_tile_imageblock_call(i); return
        if self.imageblock and c == "air.imageblock_data":
            self.imageblock_data(i); return
        if self.imageblock and c.startswith("air.write_imageblock_slice_to_texture_"):
            self.write_imageblock(i); return
        if getattr(self, "_imageblock_fc", None) and (c == "air.imageblock_data" or c.startswith("air.write_imageblock_slice_to_texture_")):
            if i.res is not None: self.vals[i.res] = self.u64(0)   # 10.INIX-719: dead in every pipeline the runtime makes (imageblock_arg)
            return
        m = re.fullmatch(r"air\.unpack\.(unorm|snorm)(4x8|2x16)\.v[24]f(?:32|16)", c)
        if m: self.unpack_norm(i, m.group(1), m.group(2)); return
        m = re.fullmatch(r"air\.pack\.(unorm|snorm)(4x8|2x16)\.v[24]f(?:32|16)", c)
        if m: self.pack_norm(i, m.group(1), m.group(2)); return
        if c == "air.pack.unorm.rgb565.v3f16": self.pack_rgb565(i); return
        if c.endswith(VISIBLE_REF_SUFFIX) and c not in self.m.funcs:
            # 10.INIX-717: a call to a [[visible]] function the pipeline links in (MTLLinkedFunctions; MPS's prefixPrimary_4xf, CoreRE's stitched deformers). Metal makes a pipeline
            # with such a call only when the call is dead under its function constants (MPSImageLinkingEnabled false) or the function is linked. The call gives an undefined value
            # here, which is right for the first case; `external NAME` tells the runtime, which does not link functions yet
            if self.guard_visible_refs:
                if "visible_error" not in self.refl: self.refl.append("visible_error")
                self.visible_table_error(self.table_entry(SLOT_VISIBLE_ERROR))
            name = c[:-len(VISIBLE_REF_SUFFIX)]
            if f"external {name}" not in self.refl: self.refl.append(f"external {name}")
            if i.res is not None: self.vals[i.res] = self.op(self.sty(i.ty), "OpUndef")
            return
        if re.fullmatch(r"air\.get_null_texture_\w+", c): self.vals[i.res] = self.u64(0); return    # bindless index 0 is the runtime's null texture
        if re.fullmatch(r"air\.is_null_texture_\w+", c):
            self.vals[i.res] = self.op(SB, "OpIEqual", self.op(SU64, "OpBitwiseAnd", self.val(args[0]), self.u64(0xFFFFFFFF)), self.u64(0)); return
        m = re.fullmatch(r"air\.(?:fast_|precise_)?sincos\.(f32|f16)", c)
        if m:   # sincos(x, &c): the sine is the result, the cosine goes through the pointer; each as the translator's own sin and cos
            pre = "air.fast_" if c.startswith("air.fast_") else "air."
            et = llparse.FLOAT if m.group(1) == "f32" else llparse.HALF
            tmp = f"{i.res}.cos"
            self.call(llparse.Inst(i.res, "call", et, [args[0]], {"callee": f"{pre}sin.{m.group(1)}", "argty": [et], "flags": []}))
            self.call(llparse.Inst(tmp, "call", et, [args[0]], {"callee": f"{pre}cos.{m.group(1)}", "argty": [et], "flags": []}))
            p = args[1]; kind = self.kind_of(p)
            if kind is None: raise Unsupported("sincos through a pointer of unknown kind")
            self.mem_store(kind, self.val(p), et, self.vals[tmp], 4 if et == llparse.FLOAT else 2); return
        m = re.fullmatch(r"air\.(dfdx|dfdy|fwidth)\.(?:v([234]))?f(16|32)", c)
        if m:   # derivatives: the device's default (coarse or fine) derivative; half through float
            derivative, width, bits = m.groups()
            et = llparse.HALF if bits == "16" else llparse.FLOAT
            expected = ("vec", int(width), et) if width else et
            if i.ty != expected or i.extra["argty"] != [expected]:
                raise Unsupported(f"invalid signature for {c}")
            st = self.sty(i.ty)
            if self.stage == "vertex" and not getattr(self, "in_ctor", False):
                # Metal's derivatives are fragment functions (Metal Shading Language specification, table 6.19): a vertex has no neighbour on the screen, so there the
                # language gives them no value. Helpers that a vertex and a fragment function share still call them (RealityKit's rounded clipping), and refusing
                # the function would lose the whole draw: zero, the derivative of a value that is the same everywhere.
                self.vals[i.res] = self.s.null(st); return
            self.require_derivatives(c)
            name = {"dfdx": "OpDPdx", "dfdy": "OpDPdy", "fwidth": "OpFwidth"}[derivative]
            if et == llparse.HALF:
                wst = ("vec", st[1], SF32) if st[0] == "vec" else SF32
                self.vals[i.res] = self.op(st, "OpFConvert", self.op(wst, name, self.op(wst, "OpFConvert", self.val(args[0])))); return
            self.vals[i.res] = self.op(st, name, self.val(args[0])); return
        if re.fullmatch(r"air\.reverse_bits\.v?\d*i(?:8|16|32|64)", c):
            st = self.sty(i.ty); et = st[2] if st[0] == "vec" else st
            if et != SU32: raise Unsupported(f"call {c}")
            self.vals[i.res] = self.op(st, "OpBitReverse", self.val(args[0])); return
        m = re.fullmatch(r"air\.(ctz|clz|popcount)\.(v\d+)?i32", c)
        if m:   # 10.INIX-717: ctz and clz of 0 are 32 (FindILsb and FindUMsb give -1 there); popcount as OpBitCount
            st = self.sty(i.ty); a = self.val(args[0])
            if m.group(1) == "popcount": self.vals[i.res] = self.op(st, "OpBitCount", a); return
            n = st[1] if st[0] == "vec" else 0
            def splat(x): return self.s.composite(st, [self.u32(x)] * n) if n else self.u32(x)
            r = self.ext(st, "FindILsb" if m.group(1) == "ctz" else "FindUMsb", [a])
            if m.group(1) == "clz": r = self.op(st, "OpISub", splat(31), r)
            bt = ("vec", n, SB) if n else SB
            self.vals[i.res] = self.op(st, "OpSelect", self.op(bt, "OpIEqual", a, splat(0)), splat(32), r); return
        if c.startswith("air.normalize_function_constant_predicate."):   # a bool constant's byte as 0 or 1
            st = self.sty(i.ty); a = self.val(args[0])
            if st == SB: self.vals[i.res] = a; return
            self.vals[i.res] = self.op(st, "OpSelect", self.op(SB, "OpINotEqual", a, self.s.c(st, 0)), self.s.c(st, 1), self.s.c(st, 0)); return
        if c == "air.is_function_constant_defined":
            if args[0][0] != "global": raise Unsupported("is_function_constant_defined of a value that is not a global")
            self.vals[i.res] = self.fc_defined(args[0][1]); return
        if self.patch and c == getattr(self, "cp_fn", None): self.control_point(i); return
        if c in ("air.get_num_samples.i32", "air.get_num_samples.i16"):   # 10.INIX-717: the pass's samples per pixel
            if self.stage != "fragment" and not self.implicit_tile_access:
                raise Unsupported(f"{c} outside a fragment or tile function")
            v = self.pass_samples_const()
            self.vals[i.res] = self.op(I16, "OpUConvert", v) if i.ty == I16 else v; return
        m = re.fullmatch(r"air\.(read|get_width|get_height|get_num_samples)_texture_2d_ms(?:\..*)?", c)
        if m: self.tex_ms(i, m.group(1)); return
        m = re.fullmatch(r"air\.(sample|sample_compare|read|gather|gather_compare)_depth_(2d|2d_array)\.(f32|v4f32)", c)
        if m: self.depth_tex(i, m.group(1), TEX_SHAPE[m.group(2)]); return
        m = re.fullmatch(r"air\.(get_width|get_height|get_array_size|get_num_mip_levels)_depth_(2d|2d_array)", c)
        if m: self.tex_query(i, m.group(1), TEX_SHAPE[m.group(2)]); return
        m = LOD_CALL.fullmatch(c)
        if m: self.tex_lod(i, m.group(1) == "clamped", TEX_SHAPE[m.group(2)]); return
        m = TEX_CALL.fullmatch(c)
        if m:
            what, shape = m.group(1), TEX_SHAPE[m.group(2)]
            if m.group(3) and what != "sample": raise Unsupported(f"call {c}")
            if what == "sample": self.sample(i, shape, grad=bool(m.group(3))); return
            if what == "gather": self.gather(i, shape); return
            if what == "read": self.read_tex(i, shape); return
            if what == "write":
                with self.guard_write(self.active_invocation()):
                    self.write_tex(i, shape)
                return
            self.tex_query(i, what, shape); return
        if c == "air.set_position_mesh":
            self.stage_store("position", self.val(args[1]), self.val(args[2])); return
        if c == "air.set_index_mesh":
            v = self.val(args[2]); it = self.sty(i.extra["argty"][2])
            if it != SU32: v = self.op(SU32, "OpUConvert", v)
            self.e(f"OpStore {self.op(('ptr', 'Workgroup', SU32), 'OpAccessChain', self.mesh['idx'], self.val(args[1]))} {v}"); return
        if c == "air.set_primitive_count_mesh":
            self.e(f"OpStore {self.mesh['count']} {self.val(args[1])}"); return
        if c == "air.set_threadgroups_per_grid_mesh_properties":
            self.e(f"OpStore {self.obj_grid} {self.val(args[1])}"); return
        if c.startswith(("llvm.memcpy.", "llvm.memmove.")): self.mem_copy(i); return
        if c.startswith("llvm.memset."): self.mem_set(i); return
        if c.startswith("air.simd_"): self.simd(i, c); return
        if c.startswith("air.quad_"): self.quad(i, c); return
        if re.fullmatch(r"air\.fence_texture_\w+", c):   # 10.INIX-717: texture.fence(): this thread's texture writes before its later reads
            self.e(f"OpMemoryBarrier {self.u32(2)} {self.u32(0x808)}"); return
        m = re.fullmatch(r"air\.is_uniform\.(i1|i8|i16|i32|i64|f16|f32)", c)
        if m:   # 10.INIX-717: is_uniform(x): x is the same in every active thread of the simdgroup
            self.s.caps.update(("GroupNonUniform", "GroupNonUniformVote")); v = self.val(args[0]); at = self.sty(i.extra["argty"][0])
            if at[0] == "int" and at[1] in (8, 16): v = self.op(SU32, "OpUConvert", v)
            r = self.op(SB, "OpGroupNonUniformAllEqual", self.u32(3), v)
            self.vals[i.res] = r if self.sty(i.ty) == SB else self.op(self.sty(i.ty), "OpSelect", r, self.s.c(self.sty(i.ty), 1), self.s.c(self.sty(i.ty), 0)); return
        if c.startswith("air.simdgroup_matrix_8x8_"): self.matrix(i, c); return
        if c == "air.discard_fragment":
            if i.ty != llparse.VOID or args:
                raise Unsupported("invalid signature for air.discard_fragment")
            if self.discarded:
                # Keep the lane active for derivatives and barriers. Guard its writes from here on.
                self.e(f"OpStore {self.discarded} {self.s.c(SB, True)}")
            elif self.stage == "fragment" and not getattr(self, "in_ctor", False):
                self.s.caps.add("DemoteToHelperInvocation")
                self.e("OpDemoteToHelperInvocation")
            else:
                raise Unsupported("discard_fragment requires a fragment or compute entry point")
            return
        if c.startswith(("air.atomic.", "air.load.system_coherent", "air.store.system_coherent")): self.atomic(i, c); return
        name = c
        for pre in ("air.fast_", "air.precise_", "air."):
            if name.startswith(pre): name = name[len(pre):]; break
        if c.startswith("llvm."): name = c[5:]
        base = name.split(".")[0]
        if c.startswith(("llvm.usub.sat.", "llvm.uadd.sat.")):
            st = self.sty(i.ty); a, b = self.val(args[0]), self.val(args[1]); et = st[2] if st[0] == "vec" else st
            bt = ("vec", st[1], SB) if st[0] == "vec" else SB
            mx = self.s.c(et, -1); zr = self.s.c(et, 0)
            if st[0] == "vec": mx, zr = self.s.composite(st, [mx] * st[1]), self.s.composite(st, [zr] * st[1])
            if "usub" in c: self.vals[i.res] = self.op(st, "OpSelect", self.op(bt, "OpULessThan", a, b), zr, self.op(st, "OpISub", a, b))
            else:
                r = self.op(st, "OpIAdd", a, b); self.vals[i.res] = self.op(st, "OpSelect", self.op(bt, "OpULessThan", r, a), mx, r)
            return
        if base in ("fmin3", "fmax3"):
            st = self.sty(i.ty); e = "FMin" if base == "fmin3" else "FMax"
            self.vals[i.res] = self.ext(st, e, [self.ext(st, e, [self.val(args[0]), self.val(args[1])]), self.val(args[2])]); return
        if base in ("any", "all") and self.sty(i.extra["argty"][0])[0] == "vec":
            self.vals[i.res] = self.op(SB, "OpAny" if base == "any" else "OpAll", self.val(args[0])); return
        if base == "dot":
            et = self.sty(i.ty); vt = self.sty(i.extra["argty"][0])
            self.vals[i.res] = self.dot(et, self.val(args[0]), self.val(args[1]), vt[1]); return
        if base == "saturate":
            st = self.sty(i.ty); et = st[2] if st[0] == "vec" else st
            z, o = self.s.c(et, 0.0), self.s.c(et, 1.0)
            if st[0] == "vec": z, o = self.s.composite(st, [z] * st[1]), self.s.composite(st, [o] * st[1])
            self.vals[i.res] = self.ext(st, "FClamp", [self.val(args[0]), z, o]); return
        if base in APPLE_FN and DIV == "wide" and (c.startswith("air.fast_") or (c.endswith("f16") and base != "fmod")):
            st = self.sty(i.ty); et = st[2] if st[0] == "vec" else st
            if et in (SF32, ("float", 16)):
                fn = getattr(self, "apple_" + base); vals = [self.val(a) for a in args]
                if et == SF32: self.vals[i.res] = self.apple_scalar(st, fn, *vals); return
                # Apple's half functions are the float function rounded to half (measured over every half: fx_h16_fn)
                wst = ("vec", st[1], SF32) if st[0] == "vec" else SF32
                self.vals[i.res] = self.op(st, "OpFConvert", self.apple_scalar(wst, fn, *[self.op(wst, "OpFConvert", v) for v in vals])); return
        if base == "fmod":   # C fmod: the sign of x, as OpFRem
            r = self.op(self.sty(i.ty), "OpFRem", self.val(args[0]), self.val(args[1]))
            if CONTRACT != "device": self.s.annot.append(f"OpDecorate {r} NoContraction")
            self.vals[i.res] = r; return
        if base in ("sinpi", "cospi"):
            st = self.sty(i.ty); et = st[2] if st[0] == "vec" else st
            if et[0] != "float": raise Unsupported(f"call {c}")
            v = self.val(args[0])
            if et == ("float", 16):
                wst = ("vec", st[1], SF32) if st[0] == "vec" else SF32
                self.vals[i.res] = self.op(st, "OpFConvert", self.sinpi(wst, SF32, base, self.op(wst, "OpFConvert", v))); return
            self.vals[i.res] = self.sinpi(st, et, base, v); return
        if base in GLSL_F or base in GLSL_I:
            st = self.sty(i.ty)
            et = st[2] if st[0] == "vec" else st
            table = GLSL_F if et[0] == "float" else GLSL_I
            if base not in table: raise Unsupported(f"call {c}")
            ext = table[base]
            if isinstance(ext, tuple): ext = ext[0] if (".s." in c or c.endswith(".s") or "smin" in c or "smax" in c or ".i" in c and "u.i" not in c) else ext[1]
            vals = [self.val(a) for a in args]
            if base in ("fma", "fmuladd"): ext = "Fma"
            if base == "mix" and et[0] == "float":
                # Apple's mix: x - x * t and y * t, in two fused steps (measured for half and float: fx_h16_ops, fx_f32_fn)
                x, y, t = vals
                self.vals[i.res] = self.fused(st, y, t, self.fused(st, self.op(st, "OpFNegate", x), t, x)); return
            if base in ("sin", "cos", "tan") and et[0] == "float" and DIV == "wide":
                self.vals[i.res] = self.trig_wide(st, et, base, vals[0]); return
            if et == ("float", 16) and base in HALF_VIA_FLOAT:
                # Apple's half functions are the float function rounded to half (measured over every half: fx_h16_fn); a driver's own half versions are coarser
                wst = ("vec", st[1], SF32) if st[0] == "vec" else SF32
                self.vals[i.res] = self.op(st, "OpFConvert", self.ext(wst, ext, [self.op(wst, "OpFConvert", v) for v in vals])); return
            self.vals[i.res] = self.op(st, f"OpExtInst {self.s.glsl} {ext}", *vals) if False else self.ext(st, ext, vals); return
        raise Unsupported(f"call {c}")

    def ext(self, st, name, vals):
        r = self.s.id(); self.e(f"{r} = OpExtInst {self.s.t(st)} {self.s.glsl} {name} {' '.join(vals)}"); return r

    def texel_type(self, ty, name):
        """(SPIR-V sampled type, AIR texel vector type) of a texture call: float for f16/f32 texels; for integer texels (32 or 16 bits) uint for `.u.` and int for `.s.`
        (Vulkan wants the image's sampled type to match the format's signedness)."""
        st = self.sty(ty); mt = st[1][0] if st[0] == "struct" else st
        if mt[0] != "vec" or mt[1] != 4: raise Unsupported(f"texel type {mt}")
        if mt[2][0] == "float": return SF32, mt
        if mt[2] in (SU32, ("int", 16)) and ".u." in name: return SU32, mt
        if mt[2] in (SU32, ("int", 16)) and ".s." in name: return ("sint", 32), mt
        raise Unsupported(f"texel type {mt} of {name}")

    def tex_result(self, r, i, sampled_ty=SF32):
        """{ <4 x T>, i8 } from a 4-component texel: half texels are converted (a half texture read on Apple GPUs returns the texel rounded to half); integer texels
        are bitcast from int and narrowed to 16 bits when the AIR type is short."""
        st = self.sty(i.ty)
        mt = st[1][0] if st[0] == "struct" else st
        if sampled_ty == ("sint", 32): r = self.op(("vec", 4, SU32), "OpBitcast", r)
        if mt[0] == "vec" and mt[2] == ("float", 16):
            if sampled_ty != ("float", 16): r = self.half_nearest(r, mt)
        elif mt == ("vec", 4, ("int", 16)): r = self.op(mt, "OpUConvert", r)
        elif mt not in (("vec", 4, SF32), ("vec", 4, SU32)): raise Unsupported(f"texel type {mt}")
        if st[0] != "struct":
            return r
        # Lowering can create temporary results with users outside the AIR function.
        # Only unwrap known AIR results that have no aggregate or status users.
        users = self.local_users().get(i.res)
        if users is not None and all(use.op == "extractvalue" and use.extra["idx"] == [0] for use in users):
            self.texel_only.add(i.res)
            return r
        return self.op(st, "OpCompositeConstruct", r, self.s.c(("int", 8), 0))

    def u4_to_h4(self, u4):
        """11.INIX-722: low 16 bits of each u32 lane bitcast to half4, keeping half denormals and NaN payloads exact."""
        self.s.caps |= {"Int16", "Float16"}
        return self.op(("vec", 4, ("float", 16)), "OpBitcast", self.op(("vec", 4, ("int", 16)), "OpUConvert", u4))

    def branch_f16u(self, handle, ret_ty, u_fn, f_fn):
        """11.INIX-722: when bit 34 of HANDLE is set (RGBA16Float texture with an RGBA16Uint view at index + UINT_VIEW_STRIDE), run U_FN() for bit-exact half bits;
        otherwise run F_FN(). A real branch avoids touching the unbound uint descriptor on non-RGBA16Float textures."""
        res = self.fvar(ret_ty, "f16u")
        bit = self.op(SB, "OpINotEqual", self.op(SU64, "OpBitwiseAnd", self.op(SU64, "OpShiftRightLogical", handle, self.u64(34)), self.u64(1)), self.u64(0))
        yes, no, done = self.new_block("huy"), self.new_block("hun"), self.new_block("hud")
        self.cur.term = ("cond", bit, yes.name, no.name)
        self.cur = yes; self.e(f"OpStore {res} {u_fn()}"); self.cur.term = ("br", done.name)
        self.cur = no;  self.e(f"OpStore {res} {f_fn()}"); self.cur.term = ("br", done.name)
        self.cur = done
        return self.op(ret_ty, "OpLoad", res)

    def half_nearest(self, r, mt, *, preserve_subnormals=False, ties_away=False):
        """Float texels to half, rounded to nearest, in integers. RADV folds an image load followed by a float-to-half conversion into a 16-bit load, which truncates
        (measured: Inferno's passthrough, 7820 of 16384 values 1 ULP low); Apple rounds to nearest. By default ties round to even and subnormal halves become zero
        (as Apple's denormal-free compile does); bicubic half results opt into round-half-away-from-zero and integer subnormal preservation."""
        n = mt[1]; u = ("vec", n, SU32); b = ("vec", n, SB); s = self.s
        k = lambda x: s.composite(u, [self.u32(x)] * n)
        bits = self.op(u, "OpBitcast", r)
        ab = self.op(u, "OpBitwiseAnd", bits, k(0x7FFFFFFF)); sign = self.op(u, "OpBitwiseAnd", self.op(u, "OpShiftRightLogical", bits, k(16)), k(0x8000))
        if ties_away:
            nbias = k(0x1000)
        else:
            odd = self.op(u, "OpBitwiseAnd", self.op(u, "OpShiftRightLogical", ab, k(13)), k(1))
            nbias = self.op(u, "OpIAdd", k(0xFFF), odd)
        norm = self.op(u, "OpShiftRightLogical", self.op(u, "OpIAdd", self.op(u, "OpISub", ab, k(0x38000000)), nbias), k(13))
        if preserve_subnormals:
            exp = self.op(u, "OpShiftRightLogical", ab, k(23))
            exp_c = self.ext(u, "UClamp", [exp, k(102), k(112)])
            shift = self.op(u, "OpISub", k(126), exp_c)
            sig = self.op(u, "OpBitwiseOr", self.op(u, "OpBitwiseAnd", ab, k(0x007FFFFF)), k(0x00800000))
            half_ulp = self.op(u, "OpShiftLeftLogical", k(1), self.op(u, "OpISub", shift, k(1)))
            if ties_away:
                sbias = half_ulp
            else:
                sodd = self.op(u, "OpBitwiseAnd", self.op(u, "OpShiftRightLogical", sig, shift), k(1))
                sbias = self.op(u, "OpIAdd", self.op(u, "OpISub", half_ulp, k(1)), sodd)
            sub_raw = self.op(u, "OpShiftRightLogical", self.op(u, "OpIAdd", sig, sbias), shift)
            sub = self.op(u, "OpSelect", self.op(b, "OpULessThan", exp, k(102)), k(0), sub_raw)
        else:
            sub = k(0)
        over = self.op(u, "OpSelect", self.op(b, "OpUGreaterThan", ab, k(0x7F800000)), k(0x7E00), k(0x7C00))
        v = self.op(u, "OpSelect", self.op(b, "OpUGreaterThanEqual", ab, k(0x47800000)), over, self.op(u, "OpSelect", self.op(b, "OpULessThan", ab, k(0x38800000)), sub, norm))
        w = self.op(("vec", n, ("int", 16)), "OpUConvert", self.op(u, "OpBitwiseOr", v, sign))
        return self.op(mt, "OpBitcast", w)

    def coord_slice(self, coord, cty, slice_op, slice_ty, float_coord):
        """Append the array slice to the coordinates (as a float for sampling)."""
        n = self.sty(cty)[1] if self.sty(cty)[0] == "vec" else 1
        if float_coord:
            sl = self.val(slice_op); stt = self.sty(slice_ty)
            if stt[0] == "int": sl = self.op(SF32, "OpConvertUToF", sl if stt == SU32 else self.op(SU32, "OpUConvert", sl))
            return self.op(("vec", n + 1, SF32), "OpCompositeConstruct", coord, sl)
        sl = self.coord32(slice_op, slice_ty)
        return self.op(("vec", n + 1, SU32), "OpCompositeConstruct", coord, sl)

    def tex_offset(self, op, ty):
        """A texel offset argument: None for zero, ("const", [ints]) for a constant, ("dyn", value) otherwise."""
        n = self.sty(ty)[1] if self.sty(ty)[0] == "vec" else 1
        if op[0] == "const":
            if op[2] in ("zero", "null", "undef", "poison"): return None
            if op[2] == "int": vals = [op[3]] * n
            elif op[2] == "splat": vals = [op[3][3] if op[3][2] == "int" else 0] * n
            elif op[2] == "vec": vals = [c[3] if c[2] == "int" else 0 for c in op[3]]
            else: raise Unsupported(f"texel offset {op[2]}")
            vals = [v - (1 << 32) if v >= 1 << 31 else v for v in vals]
            return None if not any(vals) else ("const", vals)
        return ("dyn", self.coord32(op, ty))

    def offset_operand(self, off, n):
        """The image operand for a texel offset: ConstOffset with a signed constant (or "" for none)."""
        if off is None: return None
        si = ("sint", 32)
        if off[0] == "const":
            t = ("vec", n, si) if n > 1 else si
            parts = [self.sconst(v) for v in off[1]]
            return ("ConstOffset", self.s.composite(t, parts) if n > 1 else parts[0])
        return ("Offset", off[1])

    def sconst(self, v):
        """A signed 32-bit constant (texel offsets must be signed in SPIR-V)."""
        return self.s.c(("sint", 32), v)

    def offset_coord(self, img, coord, off, n, arrayed):
        """Normalised coordinates moved by a texel offset that is not a constant (Vulkan allows Offset on gathers only): coord + offset / size."""
        self.s.caps.add("ImageQuery")
        vt = ("vec", n, SF32) if n > 1 else SF32
        dims = self.op(("vec", n + arrayed, SU32) if n + arrayed > 1 else SU32, "OpImageQuerySizeLod", img, self.u32(0))
        if arrayed: dims = self.op(("vec", n, SU32), "OpVectorShuffle", dims, dims, *[str(k) for k in range(n)]) if n > 1 else self.op(SU32, "OpCompositeExtract", dims, "0")
        size = self.op(vt, "OpConvertUToF", dims)
        o = self.op(vt, "OpConvertSToF", off[1])
        return self.op(vt, "OpFAdd", coord, self.op(vt, "OpFDiv", o, size))

    def sample(self, i, shape, grad=False):
        """After the offset (absent on cubes), a true flag selects an explicit level and a false flag selects a bias.
        The next float is min_lod_clamp (0 means no clamp). The last i32 is the mode, which must be 0.
        A compute sample with a bias needs derivative quads. Ordinary compute samples default to level 0.
        sample_texture_2d_grad takes dPdx and dPdy after the coordinates, then the clamp, offset flag and offset.
        """
        dim, arrayed = shape
        a, at = i.args, i.extra["argty"]
        if grad:
            if arrayed or dim != "2D": raise Unsupported(f"gradient sample of a {dim} texture")
            a = list(a); at = list(at)
            ga, gb, gmin = a[3], a[4], a[5]
            if not (a[8][0] == "const" and a[8][3] == 0): raise Unsupported("gradient sample with a last argument other than 0")
            a = a[:3] + [a[6], a[7], ("const", ("int", 1), "bool", False), ("const", SF32, "fp", 0.0), gmin, a[8]]
            at = at[:3] + [at[6], at[7], at[6], at[5], at[5], at[8]]
        st, mt = self.texel_type(i.ty, i.extra["callee"])
        tex, coord = self.val(a[0]), self.val(a[2])
        b = 4 if arrayed else 3   # first argument after the coordinates (and slice)
        csmp = a[1][0] == "global" and a[1][1] in self.csmp_state
        smp = None if csmp else self.val(a[1])
        # with texel offsets (all but cube): b: i1, b+1: texel offset, then b+2: i1 (a level or bias is given), b+3: the level or bias, b+4: minimum level clamp, b+5: mode
        # a cube has no offset: the i1 is at b
        if dim == "Cube": off, j = None, b
        else: off, j = self.tex_offset(a[b + 1], at[b + 1]), b + 2
        lflag, lval, lmin, lmode = a[j], a[j + 1], a[j + 2], a[j + 3]
        if not (lflag[0] == "const" and lmode[0] == "const" and lmode[3] == 0): raise Unsupported("sample with a level flag or mode that is not a constant")
        zero = lambda x: x[0] == "const" and x[2] in ("fp", "zero", "null") and not x[3]
        level = self.val(lval) if lflag[3] else None
        bias = None if lflag[3] or zero(lval) else self.val(lval)
        if bias is not None:
            if off is not None and off[0] == "dyn":
                raise Unsupported("sample with both a bias and a dynamic texel offset")
            self.require_derivatives("sample with a bias")
        minlod = None if zero(lmin) else self.val(lmin)
        n = DIM_N[dim]
        img, imgty = self.load_image(tex, False, dim, arrayed, st)
        if csmp:
            smpl, pixel = self.const_sampler(a[1][1])
            if pixel:   # coord::pixel: Vulkan's unnormalised samplers allow explicit level 0 only, so normalise here
                if dim != "2D": raise Unsupported("coord::pixel sampler on a texture other than 2D")
                if off is not None and off[0] == "dyn": raise Unsupported("coord::pixel sampler with an offset that is not a constant")
                self.s.caps.add("ImageQuery")
                dims = self.op(("vec", 3 if arrayed else 2, SU32), "OpImageQuerySizeLod", img, self.s.c(SU32, 0))
                if arrayed: dims = self.op(("vec", 2, SU32), "OpVectorShuffle", dims, dims, "0", "1")
                size = self.op(("vec", 2, SF32), "OpConvertUToF", dims)
                coord = self.op(("vec", 2, SF32), "OpFDiv", coord, size)
        else: smpl = self.load_sampler(smp)
        hw = coord     # the coordinates the hardware sample gets; apple_linear takes the offset in texels
        if off is not None and off[0] == "dyn": hw = self.offset_coord(img, coord, off, n, arrayed)
        if arrayed: hw = self.coord_slice(hw, at[2], a[3], at[3], True)
        si = self.nonuniform(self.op(("sampledimage", imgty), "OpSampledImage", img, smpl))
        v4 = ("vec", 4, st)
        opnd = self.offset_operand(off, n) if off is not None and off[0] == "const" else None
        # image operands go in bit order: Bias 1, Lod 2, Grad 4, ConstOffset 8, Offset 16, MinLod 0x80
        if grad:
            if minlod is not None: self.s.caps.add("MinLod")
            ops = [("Grad", [self.val(ga), self.val(gb)])] + ([(opnd[0], [opnd[1]])] if opnd else []) + ([("MinLod", [minlod])] if minlod is not None else [])
            r = self.op(v4, "OpImageSampleExplicitLod", si, hw, "|".join(o for o, _ in ops), *[x for _, xs in ops for x in xs])
        elif level is None and (self.stage == "fragment" or bias is not None):
            if minlod is not None: self.s.caps.add("MinLod")
            ops = ([("Bias", [bias])] if bias is not None else []) + ([(opnd[0], [opnd[1]])] if opnd else []) + ([("MinLod", [minlod])] if minlod is not None else [])
            r = self.op(v4, "OpImageSampleImplicitLod", si, hw, *(("|".join(o for o, _ in ops), *[x for _, xs in ops for x in xs]) if ops else ()))
        else:   # an explicit level (0 in a kernel or vertex function without one); min_lod_clamp raises it, as Vulkan has no MinLod with Lod
            lod = level if level is not None else self.s.c(SF32, 0.0)
            if minlod is not None: lod = self.ext(SF32, "FMax", [lod, minlod])
            r = self.op(v4, "OpImageSampleExplicitLod", si, hw, "Lod|" + opnd[0] if opnd else "Lod", lod, *((opnd[1],) if opnd else ()))
        if csmp and a[1][1] in getattr(self, "_bicubic", ()):
            if dim != "2D" or st != SF32 or grad or (off is not None and off[0] == "dyn"): raise Unsupported(f"bicubic sample of a {dim} texture, of integers, with gradients or a dynamic offset")
            if level is not None and not zero(lval) or minlod is not None: raise Unsupported("bicubic sample at a level other than 0")
            sl = self.coord32(a[3], at[3]) if arrayed else None
            filtered = self.apple_bicubic(img, coord, off, sl, tex, half_result=mt[2] == ("float", 16))
            if mt[2] == ("float", 16):
                filtered = self.half_nearest(filtered, mt, preserve_subnormals=True, ties_away=True)
                self.vals[i.res] = self.tex_result(filtered, i, ("float", 16))
            else:
                self.vals[i.res] = self.tex_result(filtered, i, st)
            return
        if dim in ("2D", "1D") and not arrayed and st == SF32 and not grad and level is None and minlod is None and bias is None:
            if csmp:
                cst = self.csmp_state[a[1][1]][0]
                # any mip filter: the runtime sets the word only for a texture of one level, where it changes nothing (fx714c's *_mip* kernels)
                linear = (cst >> 9) & 3 == 1 and (cst >> 11) & 3 == 1
            else: linear = True
            if linear:     # bit 32 of the handles: the runtime's word that the texture is 2D 8-bit unorm and the sampler linear without mipmaps (inixmtl.c: im_cmd_set_texture)
                bits = self.op(SU64, "OpShiftRightLogical", self.val(a[0]) if csmp else self.op(SU64, "OpBitwiseAnd", self.val(a[0]), self.val(a[1])), self.u64(32))
                flag = self.op(SB, "OpINotEqual", self.op(SU64, "OpBitwiseAnd", bits, self.u64(1)), self.u64(0))
                r = self.op(v4, "OpSelect", flag, self.apple_linear(si, img, coord, off) if dim == "2D" else self.apple_linear_1d(si, img, coord, off), r)
        self.vals[i.res] = self.tex_result(r, i, st)

    def gather(self, i, shape):
        """gather(sampler, coord[, slice], offset, component): OpImageGather, with the offset as ConstOffset or (ImageGatherExtended) Offset.
        11.INIX-722: for half gathers, when bit 34 of the handle is set (RGBA16Float), gather raw 16-bit bits from the RGBA16Uint view using the sampler's nearest integer-border twin."""
        dim, arrayed = shape
        if dim != "2D": raise Unsupported(f"gather on a {dim} texture")
        a, at = i.args, i.extra["argty"]
        st, mt = self.texel_type(i.ty, i.extra["callee"])
        b = 4 if arrayed else 3   # b: i1, b+1: texel offset, b+2: component, b+3: (always 0 in AIR seen so far)
        if not (a[b + 2][0] == "const" and a[b + 3][0] == "const" and a[b + 3][3] == 0): raise Unsupported("gather with a non-constant component or a last argument other than 0")
        comp = a[b + 2][3]
        csmp = a[1][0] == "global" and a[1][1] in self.csmp_state
        tex = self.val(a[0])
        smp_h = None if csmp else self.val(a[1])
        coord0 = self.val(a[2])
        off = self.tex_offset(a[b + 1], at[b + 1])
        opnd = self.offset_operand(off, 2)
        if opnd and opnd[0] == "Offset": self.s.caps.add("ImageGatherExtended")
        def prep_coord(img, pixel):
            coord = coord0
            if pixel:   # 10.INIX-717: coord::pixel, normalised by the level-0 size as sample() does
                self.s.caps.add("ImageQuery")
                dims = self.op(("vec", 3 if arrayed else 2, SU32), "OpImageQuerySizeLod", img, self.s.c(SU32, 0))
                if arrayed: dims = self.op(("vec", 2, SU32), "OpVectorShuffle", dims, dims, "0", "1")
                coord = self.op(("vec", 2, SF32), "OpFDiv", coord, self.op(("vec", 2, SF32), "OpConvertUToF", dims))
            if arrayed: coord = self.coord_slice(coord, at[2], a[3], at[3], True)
            return coord
        def do_float():
            img, imgty = self.load_image(tex, False, dim, arrayed, st)
            smpl, pixel = self.const_sampler(a[1][1]) if csmp else (self.load_sampler(smp_h), 0)
            si = self.nonuniform(self.op(("sampledimage", imgty), "OpSampledImage", img, smpl))
            return self.op(("vec", 4, st), "OpImageGather", si, prep_coord(img, pixel), self.u32(comp), *((opnd[0], opnd[1]) if opnd else ()))
        if mt == ("vec", 4, ("float", 16)):
            def do_uint():
                uimg, uimgty = self.load_image(tex, False, dim, arrayed, SU32, offset=UINT_VIEW_STRIDE)
                usmpl, pixel = self.const_sampler(a[1][1], offset=SMP_STRIDE) if csmp else (self.load_sampler(smp_h, offset=SMP_STRIDE), 0)
                usi = self.nonuniform(self.op(("sampledimage", uimgty), "OpSampledImage", uimg, usmpl))
                return self.u4_to_h4(self.op(("vec", 4, SU32), "OpImageGather", usi, prep_coord(uimg, pixel), self.u32(comp), *((opnd[0], opnd[1]) if opnd else ())))
            self.vals[i.res] = self.tex_result(self.branch_f16u(tex, mt, do_uint, lambda: self.half_nearest(do_float(), mt)), i, ("float", 16)); return
        self.vals[i.res] = self.tex_result(do_float(), i, st)

    def apple_linear(self, si, img, coord, off=None, gather=None, slice_=None):
        """Linear filtering of an 8-bit unorm 2D texture as Apple's GPU does it (measured: fx647's fx_filt_* kernels, every one of 20480 samples equal, Xcode 26 on the
        macOS VM's paravirtual device): the texel position u = p * size - 0.5 in float, rounded to 1/256 texel, half up; weights in 1/256 from its fraction; the
        weighted sum of the integer texels rounded, half up, to 1/16 of a unorm step, k; the float nearest k / 4080. A driver weighs the texels more finely and
        rounds only to float. The four texels come from gathers at the centre of the footprint, so the sampler's address mode still applies.
        10.INIX-717 (fx714f fx_dcmp): a linear depth compare filters its four 0-or-1 compare results the same way (gather: a function of the footprint centre that
        returns them, OpImageDrefGather; slice_: the array slice for the gather's coordinates); the result is the first component."""
        s = self.s; V2 = ("vec", 2, SF32); V4 = ("vec", 4, SF32)
        nc = lambda r: (s.annot.append(f"OpDecorate {r} NoContraction"), r)[1]
        c2 = lambda x: s.composite(V2, [s.c(SF32, x)] * 2); c4 = lambda x: s.composite(V4, [s.c(SF32, x)] * 4)
        s.caps.add("ImageQuery")
        size = self.op(V2, "OpConvertUToF", self.size2(img, slice_ is not None))
        u = nc(self.op(V2, "OpFSub", nc(self.op(V2, "OpFMul", coord, size)), c2(0.5)))
        q = self.ext(V2, "Floor", [nc(self.op(V2, "OpFAdd", nc(self.op(V2, "OpFMul", u, c2(256.0))), c2(0.5)))])
        i0 = self.ext(V2, "Floor", [nc(self.op(V2, "OpFMul", q, c2(1.0 / 256)))])
        w = nc(self.op(V2, "OpFSub", q, nc(self.op(V2, "OpFMul", i0, c2(256.0)))))
        if off is not None:   # a texel offset moves the footprint by whole texels; the weights stay
            o = s.composite(V2, [s.c(SF32, float(v)) for v in off[1]]) if off[0] == "const" else self.op(V2, "OpConvertSToF", off[1])
            i0 = self.op(V2, "OpFAdd", i0, o)
        at = self.op(V2, "OpFDiv", nc(self.op(V2, "OpFAdd", i0, c2(1.0))), size)
        wa, wb = (self.op(SF32, "OpCompositeExtract", w, str(k)) for k in (0, 1))
        va, vb = (nc(self.op(SF32, "OpFSub", s.c(SF32, 256.0), x)) for x in (wa, wb))
        mul = lambda x, y: nc(self.op(SF32, "OpFMul", x, y))
        wt = self.op(V4, "OpCompositeConstruct", mul(va, wb), mul(wa, wb), mul(wa, vb), mul(va, vb))   # gather order: (x0, y1), (x1, y1), (x1, y0), (x0, y0)
        if slice_ is not None: at = self.op(("vec", 3, SF32), "OpCompositeConstruct", self.op(SF32, "OpCompositeExtract", at, "0"), self.op(SF32, "OpCompositeExtract", at, "1"), slice_)
        sums = []
        for k in range(1 if gather else 4):
            g = gather(at) if gather else self.op(V4, "OpImageGather", si, at, self.u32(k))
            t = self.ext(V4, "Floor", [nc(self.op(V4, "OpFAdd", nc(self.op(V4, "OpFMul", g, c4(255.0))), c4(0.5)))])
            sums.append(nc(self.op(SF32, "OpDot", t, wt)))   # integers below 2^24: exact
        if gather: sums = sums * 4
        kq = self.ext(V4, "Floor", [nc(self.op(V4, "OpFAdd", nc(self.op(V4, "OpFMul", self.op(V4, "OpCompositeConstruct", *sums), c4(1.0 / 4096))), c4(0.5)))])
        if DIV == "wide":
            D4 = ("vec", 4, ("float", 64))
            return self.op(V4, "OpFConvert", self.op(D4, "OpFDiv", self.op(D4, "OpFConvert", kq), s.composite(D4, [s.c(("float", 64), 4080.0)] * 4)))
        return self.op(V4, "OpFDiv", kq, c4(4080.0))

    def apple_bicubic(self, img, coord, off, slice_, handle, *, half_result=False):
        """10.INIX-719: filter::bicubic with clamp_to_edge (CoreRE's immersion masks, MPSImage's guided filter; measured: fx714d's fx_smp_bicubic and fx_smp_bicubic_px on
        Xcode 27, and fx719's impulses). Catmull-Rom weights of the texel position u = p * size - 0.5 rounded to 1/256 texel, half up (as apple_linear), over the 4x4
        texels around it, read with clamped coordinates. For an 8-bit unorm texture (bit 32 of the handle, as apple_linear) the weighted sum of the integer texels is
        rounded half up to 1/16 of a unorm step and clamped to [0, 1]; otherwise it is the weighted sum of the texels. In double under INIX_AIR_DIV=wide."""
        s = self.s; V2 = ("vec", 2, SF32); V4 = ("vec", 4, SF32); I2 = ("vec", 2, ("sint", 32))
        D = ("float", 64) if DIV == "wide" else SF32; D4 = ("vec", 4, D)
        nc = lambda r: (s.annot.append(f"OpDecorate {r} NoContraction"), r)[1]
        c2 = lambda x: s.composite(V2, [s.c(SF32, x)] * 2)
        s.caps.add("ImageQuery")
        dims = self.size2(img, slice_ is not None)
        size = self.op(V2, "OpConvertUToF", dims)
        u = nc(self.op(V2, "OpFSub", nc(self.op(V2, "OpFMul", coord, size)), c2(0.5)))
        q = self.ext(V2, "Floor", [nc(self.op(V2, "OpFAdd", nc(self.op(V2, "OpFMul", u, c2(256.0))), c2(0.5)))])
        i0 = self.ext(V2, "Floor", [nc(self.op(V2, "OpFMul", q, c2(1.0 / 256)))])
        fr = nc(self.op(V2, "OpFMul", nc(self.op(V2, "OpFSub", q, nc(self.op(V2, "OpFMul", i0, c2(256.0))))), c2(1.0 / 256)))
        base = self.op(I2, "OpConvertFToS", i0)
        if off is not None: base = self.op(I2, "OpIAdd", base, s.composite(I2, [s.c(("sint", 32), int(v)) for v in off[1]]))
        hi = self.op(I2, "OpISub", self.op(I2, "OpBitcast", dims), s.composite(I2, [s.c(("sint", 32), 1)] * 2))
        unorm = self.op(SB, "OpINotEqual", self.op(SU64, "OpBitwiseAnd", self.op(SU64, "OpShiftRightLogical", handle, self.u64(32)), self.u64(1)), self.u64(0))

        def weights(f):
            f = self.op(D, "OpFConvert", f) if D != SF32 else f
            f2 = nc(self.op(D, "OpFMul", f, f))
            f3 = nc(self.op(D, "OpFMul", f2, f))
            # Round the cubic term before computing the weights on each axis.
            # The fx719 impulse capture and fx714d random capture support this approximation.
            scaled = nc(self.op(D, "OpFMul", f3, s.c(D, 4096.0)))
            rounded = self.ext(D, "RoundEven", [scaled])
            rounded = nc(self.op(D, "OpFMul", rounded, s.c(D, 1.0 / 4096)))
            f3 = rounded if half_result else self.op(D, "OpSelect", unorm, rounded, f3)
            lin = lambda *terms: self._lin(D, terms, nc)
            return [lin((f3, -0.5), (f2, 1.0), (f, -0.5)), lin((f3, 1.5), (f2, -2.5), (None, 1.0)), lin((f3, -1.5), (f2, 2.0), (f, 0.5)), lin((f3, 0.5), (f2, -0.5))]
        wx = weights(self.op(SF32, "OpCompositeExtract", fr, "0")); wy = weights(self.op(SF32, "OpCompositeExtract", fr, "1"))
        acc = s.composite(D4, [s.c(D, 0.0)] * 4)
        for dy in range(4):
            row = s.composite(D4, [s.c(D, 0.0)] * 4)
            for dx in range(4):
                p = self.op(I2, "OpIAdd", base, s.composite(I2, [s.c(("sint", 32), dx - 1), s.c(("sint", 32), dy - 1)]))
                p = self.ext(I2, "SClamp", [p, s.composite(I2, [s.c(("sint", 32), 0)] * 2), hi])
                pc = self.op(("vec", 2, SU32), "OpBitcast", p)
                if slice_ is not None: pc = self.op(("vec", 3, SU32), "OpCompositeConstruct", pc, slice_)
                t = self.op(V4, "OpImageFetch", img, pc, "Lod", self.u32(0))
                t8 = self.ext(V4, "Floor", [nc(self.op(V4, "OpFAdd", nc(self.op(V4, "OpFMul", t, s.composite(V4, [s.c(SF32, 255.0)] * 4))), s.composite(V4, [s.c(SF32, 0.5)] * 4)))])
                tv = self.op(V4, "OpSelect", self.op(("vec", 4, SB), "OpCompositeConstruct", *[unorm] * 4), t8, t)
                if D != SF32: tv = self.op(D4, "OpFConvert", tv)
                row = nc(self.op(D4, "OpFAdd", row, nc(self.op(D4, "OpVectorTimesScalar", tv, wx[dx]))))
            acc = nc(self.op(D4, "OpFAdd", acc, nc(self.op(D4, "OpVectorTimesScalar", row, wy[dy]))))
        k4 = lambda x: s.composite(D4, [s.c(D, x)] * 4)
        kq = self.ext(D4, "FClamp", [self.ext(D4, "Floor", [nc(self.op(D4, "OpFAdd", nc(self.op(D4, "OpFMul", acc, k4(16.0))), k4(0.5)))]), k4(0.0), k4(4080.0)])
        un = self.op(D4, "OpFDiv", kq, k4(4080.0))
        r = self.op(D4, "OpSelect", self.op(("vec", 4, SB), "OpCompositeConstruct", *[unorm] * 4), un, acc)
        return r if D == SF32 else self.op(V4, "OpFConvert", r)

    def _lin(self, D, terms, nc):
        """sum of x * k over TERMS (x None: the constant k)"""
        r = None
        for x, k in terms:
            t = self.s.c(D, k) if x is None else nc(self.op(D, "OpFMul", x, self.s.c(D, k)))
            r = t if r is None else nc(self.op(D, "OpFAdd", r, t))
        return r

    def size2(self, img, arrayed):
        """Width and height of level 0 (of an array texture too)."""
        if not arrayed: return self.op(("vec", 2, SU32), "OpImageQuerySizeLod", img, self.u32(0))
        d = self.op(("vec", 3, SU32), "OpImageQuerySizeLod", img, self.u32(0))
        return self.op(("vec", 2, SU32), "OpVectorShuffle", d, d, "0", "1")

    def apple_linear_depth(self, si, img, coord, off=None, slice_=None):
        """10.INIX-717 (fx714f fx_dsmp, fx_darr; Mac run 42182817306): linear filtering of a depth32Float texture on the Mac. The weights are apple_linear's (the
        texel position rounded to 1/256, half up); the weighted sum of the float depths is rounded once to float (computed here in double, where each product
        of a 24-bit depth and a 16-bit weight is exact). This model matches 1020 of fx_dsmp's 1024 samples; the four others are 1 ULP away, each with a
        neighbour clamped at the edge."""
        s = self.s; V2 = ("vec", 2, SF32); V4 = ("vec", 4, SF32); F64 = ("float", 64); D4 = ("vec", 4, F64)
        s.caps.add("Float64")
        nc = lambda r: (s.annot.append(f"OpDecorate {r} NoContraction"), r)[1]
        c2 = lambda x: s.composite(V2, [s.c(SF32, x)] * 2)
        s.caps.add("ImageQuery")
        size = self.op(V2, "OpConvertUToF", self.size2(img, slice_ is not None))
        u = nc(self.op(V2, "OpFSub", nc(self.op(V2, "OpFMul", coord, size)), c2(0.5)))
        q = self.ext(V2, "Floor", [nc(self.op(V2, "OpFAdd", nc(self.op(V2, "OpFMul", u, c2(256.0))), c2(0.5)))])
        i0 = self.ext(V2, "Floor", [nc(self.op(V2, "OpFMul", q, c2(1.0 / 256)))])
        w = nc(self.op(V2, "OpFSub", q, nc(self.op(V2, "OpFMul", i0, c2(256.0)))))
        if off is not None:
            o = s.composite(V2, [s.c(SF32, float(v)) for v in off[1]]) if off[0] == "const" else self.op(V2, "OpConvertSToF", off[1])
            i0 = self.op(V2, "OpFAdd", i0, o)
        at = self.op(V2, "OpFDiv", nc(self.op(V2, "OpFAdd", i0, c2(1.0))), size)
        if slice_ is not None: at = self.op(("vec", 3, SF32), "OpCompositeConstruct", self.op(SF32, "OpCompositeExtract", at, "0"), self.op(SF32, "OpCompositeExtract", at, "1"), slice_)
        wa, wb = (self.op(SF32, "OpCompositeExtract", w, str(k)) for k in (0, 1))
        va, vb = (nc(self.op(SF32, "OpFSub", s.c(SF32, 256.0), x)) for x in (wa, wb))
        mul = lambda x, y: nc(self.op(SF32, "OpFMul", x, y))
        wt = self.op(D4, "OpFConvert", self.op(V4, "OpCompositeConstruct", mul(va, wb), mul(wa, wb), mul(wa, vb), mul(va, vb)))
        g = self.op(D4, "OpFConvert", self.op(V4, "OpImageGather", si, at, self.u32(0)))
        p = nc(self.op(D4, "OpFMul", g, wt))
        e = [self.op(F64, "OpCompositeExtract", p, str(k)) for k in range(4)]
        sm = nc(self.op(F64, "OpFAdd", nc(self.op(F64, "OpFAdd", e[0], e[1])), nc(self.op(F64, "OpFAdd", e[2], e[3]))))
        return self.op(SF32, "OpFConvert", nc(self.op(F64, "OpFMul", sm, s.c(F64, 1.0 / 65536))))

    def apple_linear_1d(self, si, img, coord, off=None):
        """apple_linear for a 1D texture (10.INIX-714, fx714e fx_1d): the same 1/256 texel position and weights, and the two texels read by sampling their
        centres (exact under any filter, and the sampler's address mode applies); the weighted sum, in 1/256, rounded half up to 1/16 of a unorm step."""
        s = self.s; V4 = ("vec", 4, SF32)
        nc = lambda r: (s.annot.append(f"OpDecorate {r} NoContraction"), r)[1]
        c4 = lambda x: s.composite(V4, [s.c(SF32, x)] * 4)
        s.caps.add("ImageQuery")
        size = self.op(SF32, "OpConvertUToF", self.op(SU32, "OpImageQuerySizeLod", img, self.u32(0)))
        u = nc(self.op(SF32, "OpFSub", nc(self.op(SF32, "OpFMul", coord, size)), s.c(SF32, 0.5)))
        q = self.ext(SF32, "Floor", [nc(self.op(SF32, "OpFAdd", nc(self.op(SF32, "OpFMul", u, s.c(SF32, 256.0))), s.c(SF32, 0.5)))])
        i0 = self.ext(SF32, "Floor", [nc(self.op(SF32, "OpFMul", q, s.c(SF32, 1.0 / 256)))])
        w = nc(self.op(SF32, "OpFSub", q, nc(self.op(SF32, "OpFMul", i0, s.c(SF32, 256.0)))))
        if off is not None: i0 = self.op(SF32, "OpFAdd", i0, s.c(SF32, float(off[1][0] if isinstance(off[1], (list, tuple)) else off[1])) if off[0] == "const" else self.op(SF32, "OpConvertSToF", off[1]))
        def texel(k):
            at = self.op(SF32, "OpFDiv", nc(self.op(SF32, "OpFAdd", i0, s.c(SF32, k))), size)
            g = self.op(V4, "OpImageSampleExplicitLod", si, at, "Lod", s.c(SF32, 0.0))
            return self.ext(V4, "Floor", [nc(self.op(V4, "OpFAdd", nc(self.op(V4, "OpFMul", g, c4(255.0))), c4(0.5)))])
        t0, t1 = texel(0.5), texel(1.5)
        sp = lambda x: s.composite(V4, [x] * 4)
        sm = nc(self.op(V4, "OpFAdd", nc(self.op(V4, "OpVectorTimesScalar", t0, nc(self.op(SF32, "OpFSub", s.c(SF32, 256.0), w)))), nc(self.op(V4, "OpVectorTimesScalar", t1, w))))
        kq = self.ext(V4, "Floor", [nc(self.op(V4, "OpFAdd", nc(self.op(V4, "OpFMul", sm, c4(1.0 / 16))), c4(0.5)))])
        if DIV == "wide":
            D4 = ("vec", 4, ("float", 64))
            return self.op(V4, "OpFConvert", self.op(D4, "OpFDiv", self.op(D4, "OpFConvert", kq), s.composite(D4, [s.c(("float", 64), 4080.0)] * 4)))
        return self.op(V4, "OpFDiv", kq, c4(4080.0))

    def read_tex(self, i, shape):
        dim, arrayed = shape
        if dim == "Cube": return self.read_cube(i, arrayed)
        a, at = i.args, i.extra["argty"]
        st, mt = self.texel_type(i.ty, i.extra["callee"])
        if at[1] != ("ptr", 2):
            # 10.INIX-714 (fx714e, Xcode 27): a read of a sample-access texture has no second pointer and no offset: (tex, coord, [slice], lod, i32 0).
            # Rebuilt into the long form with a zero offset, read through the sampled image.
            k = 3 if arrayed else 2
            a = [a[0], None] + list(a[1:k]) + [("const", at[1], "zero", None), a[k], ("const", ("int", 32), "int", 1)]
            at = [at[0], ("ptr", 2)] + list(at[1:k]) + [at[1], at[k], ("int", 32)]
        tex, coord = self.val(a[0]), self.coord32(a[2], at[2])
        n = DIM_N[dim]
        b = 4 if arrayed else 3   # offset, lod, access follow
        if arrayed: coord = self.coord_slice(coord, ("vec", n, SU32) if n > 1 else SU32, a[3], at[3], False)
        if not (a[b][0] == "const" and a[b][2] in ("zero", "null")) and not (a[b][0] == "const" and a[b][2] == "int" and a[b][3] == 0): raise Unsupported("read_texture with an offset")
        lod = self.coord32(a[b + 1], at[b + 1]); access = a[b + 2][3] if a[b + 2][0] == "const" else 1
        v4 = ("vec", 4, st)
        if access == 1:
            if mt == ("vec", 4, ("float", 16)):
                def do_uint():
                    uimg, _ = self.load_image(tex, False, dim, arrayed, SU32, offset=UINT_VIEW_STRIDE)
                    return self.u4_to_h4(self.op(("vec", 4, SU32), "OpImageFetch", uimg, coord, "Lod", lod))
                def do_float():
                    img, _ = self.load_image(tex, False, dim, arrayed, st)
                    return self.half_nearest(self.op(v4, "OpImageFetch", img, coord, "Lod", lod), mt)
                self.vals[i.res] = self.tex_result(self.branch_f16u(tex, mt, do_uint, do_float), i, ("float", 16)); return
            img, _ = self.load_image(tex, False, dim, arrayed, st)
            r = self.op(v4, "OpImageFetch", img, coord, "Lod", lod)
        else:
            img, _ = self.load_image(tex, True, dim, arrayed, st)
            r = self.op(v4, "OpImageRead", img, coord)
            if st == SF32: r = self.storage_colour(tex, r, False)
            r = self.storage_swizzle(tex, r, st)
        self.vals[i.res] = self.tex_result(r, i, st)

    def depth_tex(self, i, what, shape):
        """10.INIX-717 (fx714f, Mac run 42182817306, Xcode 27): depth2d and depth2d_array. Each call has an `i32 1` after the sampler (after the texture for read);
        the rest is the colour call's arguments, a compare call's reference after the coordinates (and slice), a gather's without the component. sample, read and
        gather are the colour calls on the same view, component 0 (a gather: the depths of the four texels); sample_compare and gather_compare are Dref operations
        through a constexpr sampler with its compare function (bits 16-19 of the sampler word)."""
        dim, arrayed = shape; c = i.extra["callee"]; a, at = list(i.args), list(i.extra["argty"])
        k = 1 if what == "read" and at[1] != ("ptr", 2) else 2   # a read of a read-access texture has the long form (tex, ptr, i32 1, coord, [slice], offset, lod, access)
        if not (len(a) > k and a[k][0] == "const" and a[k][3] == 1): raise Unsupported(f"{c} without its i32 1")
        a, at = a[:k] + a[k + 1:], at[:k] + at[k + 1:]
        v4 = ("vec", 4, SF32)
        sh = "2d_array" if arrayed else "2d"
        if what == "sample" and a[1][0] == "global" and a[1][1] in self.csmp_state and DIV == "wide":   # Float64, as the runtime asks for on devices that have it
            cst = self.csmp_state[a[1][1]][0]; b = 4 if arrayed else 3
            lflag, lval, lmin = a[b + 2], a[b + 3], a[b + 4]
            zero = lambda x: x[0] == "const" and x[2] in ("fp", "zero", "null") and not x[3]
            off = self.tex_offset(a[b + 1], at[b + 1])
            if (cst >> 9) & 3 == 1 and (cst >> 11) & 3 == 1 and (cst >> 13) & 3 == 0 and not (cst >> 15) & 1 and lflag[0] == "const" and zero(lval) and zero(lmin) \
                    and (off is None or off[0] == "const"):
                smpl, _ = self.const_sampler(a[1][1])
                img, imgty = self.load_image(self.val(a[0]), False, dim, arrayed, SF32)
                si = self.nonuniform(self.op(("sampledimage", imgty), "OpSampledImage", img, smpl))
                coord = self.val(a[2]); sl = None
                if arrayed: sl = self.op(SF32, "OpCompositeExtract", self.coord_slice(coord, at[2], a[3], at[3], True), "2")
                r = self.apple_linear_depth(si, img, coord, off, sl)
                self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeInsert", r, self.s.null(self.sty(i.ty)), "0"); return
        if what in ("sample", "read"):
            # Give this temporary a key outside the AIR SSA namespace.
            tmp = llparse.Inst(object(), "call", ("struct", (("vec", 4, llparse.FLOAT), ("int", 8)), False), a, {"callee": f"air.{what}_texture_{sh}.v4f32", "argty": at, "flags": []})
            (self.sample(tmp, shape) if what == "sample" else self.read_tex(tmp, shape))
            r = self.vals.pop(tmp.res)
            self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeInsert", self.op(SF32, "OpCompositeExtract", r, "0", "0"), self.s.null(self.sty(i.ty)), "0"); return
        if what == "gather":
            b = 4 if arrayed else 3
            a = a[:b + 2] + [("const", ("int", 32), "int", 0)] + a[b + 2:]; at = at[:b + 2] + [("int", 32)] + at[b + 2:]
            tmp = llparse.Inst(i.res, "call", i.ty, a, {"callee": f"air.gather_texture_{sh}.v4f32", "argty": at, "flags": []})
            self.gather(tmp, shape); return
        # compare: (tex, smp, coord, [slice], ref, i1, offset[, i1, lod/bias, min_lod], i32 0)
        if not (a[1][0] == "global" and a[1][1] in self.csmp_state): raise Unsupported(f"{c} with a sampler argument (only constexpr samplers carry the compare function here)")
        smpl, pixel = self.const_sampler(a[1][1], compare=True)
        if pixel: raise Unsupported(f"{c} with a coord::pixel sampler")
        img, imgty = self.load_image(self.val(a[0]), False, dim, arrayed, SF32, 0, 1)
        coord = self.val(a[2]); b = 3
        if arrayed: coord = self.coord_slice(coord, at[2], a[3], at[3], True); b = 4
        ref = self.val(a[b]); off = self.tex_offset(a[b + 2], at[b + 2])
        opnd = self.offset_operand(off, 2) if off is not None else None
        if opnd and opnd[0] == "Offset": self.s.caps.add("ImageGatherExtended")
        si = self.nonuniform(self.op(("sampledimage", imgty), "OpSampledImage", img, smpl))
        if what == "gather_compare":
            if not (a[b + 3][0] == "const" and a[b + 3][3] == 0): raise Unsupported(f"{c} with a last argument other than 0")
            r = self.op(v4, "OpImageDrefGather", si, coord, ref, *((opnd[0], opnd[1]) if opnd else ()))
            self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeInsert", r, self.s.null(self.sty(i.ty)), "0"); return
        lflag, lval, lmin, lmode = a[b + 3], a[b + 4], a[b + 5], a[b + 6]
        zero = lambda x: x[0] == "const" and x[2] in ("fp", "zero", "null") and not x[3]
        if not (lflag[0] == "const" and lmode[0] == "const" and lmode[3] == 0 and zero(lmin)): raise Unsupported(f"{c} with a level clamp or a mode")
        if lflag[3]: lod = self.val(lval)
        elif zero(lval): lod = None
        else: raise Unsupported(f"{c} with a bias")
        cst = self.csmp_state[a[1][1]][0]
        if (cst >> 9) & 3 == 1 and (cst >> 11) & 3 == 1 and lod is None and (off is None or off[0] == "const"):   # Apple's filter of the compare results (apple_linear)
            c2 = self.op(("vec", 2, SF32), "OpVectorShuffle", coord, coord, "0", "1") if arrayed else coord
            sl = self.op(SF32, "OpCompositeExtract", coord, "2") if arrayed else None
            r4 = self.apple_linear(si, img, c2, off, gather=lambda at: self.op(v4, "OpImageDrefGather", si, at, ref), slice_=sl)
            self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeInsert", self.op(SF32, "OpCompositeExtract", r4, "0"), self.s.null(self.sty(i.ty)), "0"); return
        if self.stage == "fragment" and lod is None:
            r = self.op(SF32, "OpImageSampleDrefImplicitLod", si, coord, ref, *((opnd[0], opnd[1]) if opnd else ()))
        else:
            lod = lod if lod is not None else self.s.c(SF32, 0.0)
            r = self.op(SF32, "OpImageSampleDrefExplicitLod", si, coord, ref, "Lod|" + opnd[0] if opnd else "Lod", lod, *((opnd[1],) if opnd else ()))
        self.vals[i.res] = self.op(self.sty(i.ty), "OpCompositeInsert", r, self.s.null(self.sty(i.ty)), "0")

    def tex_ms(self, i, what):
        """10.INIX-717: texture2d_ms. read(tex, sampler slot, coord, sample, access) is OpImageFetch with Sample; the queries are OpImageQuerySize and OpImageQuerySamples."""
        a, at = i.args, i.extra["argty"]
        self.s.caps.add("ImageQuery") if what != "read" else None
        if what == "read":
            st, mt = self.texel_type(i.ty, i.extra["callee"])
            if len(a) != 5 or at[1] != ("ptr", 2): raise Unsupported(f"call {i.extra['callee']}")
            tex, coord, samp = self.val(a[0]), self.coord32(a[2], at[2]), self.coord32(a[3], at[3])
            if mt == ("vec", 4, ("float", 16)):
                def do_uint():
                    uimg, _ = self.load_image(tex, False, "2D", 0, SU32, 1, offset=UINT_VIEW_STRIDE)
                    return self.u4_to_h4(self.op(("vec", 4, SU32), "OpImageFetch", uimg, coord, "Sample", samp))
                def do_float():
                    img, _ = self.load_image(tex, False, "2D", 0, st, 1)
                    return self.half_nearest(self.op(("vec", 4, st), "OpImageFetch", img, coord, "Sample", samp), mt)
                self.vals[i.res] = self.tex_result(self.branch_f16u(tex, mt, do_uint, do_float), i, ("float", 16)); return
            img, _ = self.load_image(tex, False, "2D", 0, st, 1)
            r = self.op(("vec", 4, st), "OpImageFetch", img, coord, "Sample", samp)
            self.vals[i.res] = self.tex_result(r, i, st); return
        img, _ = self.load_image(self.val(a[0]), False, "2D", 0, SF32, 1)
        if what == "get_num_samples": r = self.op(SU32, "OpImageQuerySamples", img)
        else: r = self.op(SU32, "OpCompositeExtract", self.op(("vec", 2, SU32), "OpImageQuerySize", img), "0" if what == "get_width" else "1")
        rt = self.sty(i.ty)
        self.vals[i.res] = r if rt == SU32 else self.op(rt, "OpUConvert", r)

    # ---- 10.INIX-719: cube reads and writes, unpack, stencil output, attachment reads other than 0 ---------------------------------------------------------------------------
    def read_cube(self, i, arrayed):
        """read() of a cube texture (CoreRE's copyCubeMap, generateClampedMap): (tex, sampler, coord, face, lod, access). Vulkan cannot fetch from a cube view, so the texel is
        sampled at its centre with a nearest, clamped sampler at level lod: the direction to the centre of texel (x, y) of the face, major axis 1, selects that texel exactly
        (faces as Vulkan's and Metal's cube maps number them: +X, -X, +Y, -Y, +Z, -Z).
        11.INIX-722: for half reads, when bit 34 of the handle is set (RGBA16Float), fetch raw 16-bit bits from the 2D-array RGBA16Uint view at index + UINT_VIEW_STRIDE."""
        if arrayed: raise Unsupported("read of a cube array texture")
        a, at = list(i.args), list(i.extra["argty"])
        if len(a) == 5 and at[1] != ("ptr", 2): a, at = a[:1] + [None] + a[1:], at[:1] + [("ptr", 2)] + at[1:]   # the form without the read sampler (older compilers)
        if len(a) != 6 or at[1] != ("ptr", 2): raise Unsupported(f"call {i.extra['callee']}")
        st, mt = self.texel_type(i.ty, i.extra["callee"])
        s = self.s; V2 = ("vec", 2, SF32); V3 = ("vec", 3, SF32); V4 = ("vec", 4, st)
        tex = self.val(a[0])
        xy_u = self.coord32(a[2], at[2])
        face, lod = self.coord32(a[3], at[3]), self.coord32(a[4], at[4])
        def do_float():
            img, imgty = self.load_image(tex, False, "Cube", 0, st)
            s.caps.add("ImageQuery")
            size = self.op(V2, "OpConvertUToF", self.op(("vec", 2, SU32), "OpImageQuerySizeLod", img, lod))
            xy = self.op(V2, "OpConvertUToF", xy_u)
            k2 = lambda x: s.composite(V2, [s.c(SF32, x)] * 2)
            uv = self.op(V2, "OpFSub", self.op(V2, "OpFDiv", self.op(V2, "OpFMul", self.op(V2, "OpFAdd", xy, k2(0.5)), k2(2.0)), size), k2(1.0))
            u, v = self.op(SF32, "OpCompositeExtract", uv, "0"), self.op(SF32, "OpCompositeExtract", uv, "1")
            nu, nv, one, mone = self.op(SF32, "OpFNegate", u), self.op(SF32, "OpFNegate", v), s.c(SF32, 1.0), s.c(SF32, -1.0)
            faces = [(one, nv, nu), (mone, nv, u), (u, one, v), (u, mone, nv), (u, nv, one), (nu, nv, mone)]
            d = self.op(V3, "OpCompositeConstruct", *faces[5])
            for k in range(4, -1, -1):
                d = self.op(V3, "OpSelect", self.op(SB, "OpIEqual", face, self.u32(k)), self.op(V3, "OpCompositeConstruct", *faces[k]), d)
            smp = self.runtime_sampler((0, 0, 1, 0, 0, 0))   # nearest, nearest between levels, clamp to edge
            si = self.nonuniform(self.op(("sampledimage", imgty), "OpSampledImage", img, smp))
            return self.op(V4, "OpImageSampleExplicitLod", si, d, "Lod", self.op(SF32, "OpConvertUToF", lod))
        if mt == ("vec", 4, ("float", 16)):
            def do_uint():
                uimg, _ = self.load_image(tex, False, "2D", 1, SU32, offset=UINT_VIEW_STRIDE)
                c3 = self.op(("vec", 3, SU32), "OpCompositeConstruct", xy_u, face)
                return self.u4_to_h4(self.op(("vec", 4, SU32), "OpImageFetch", uimg, c3, "Lod", lod))
            self.vals[i.res] = self.tex_result(self.branch_f16u(tex, mt, do_uint, lambda: self.half_nearest(do_float(), mt)), i, ("float", 16)); return
        self.vals[i.res] = self.tex_result(do_float(), i, st)

    def storage_mip_level(self, lod, ty):
        """Level zero uses the base binding. Other levels use per-mip storage views."""
        if lod[0] == "const":
            if lod[2] in ("zero", "null"):
                return None
            if lod[2] == "int":
                level = lod[3]
                if not 0 <= level < LEVEL_VIEWS:
                    raise Unsupported(f"storage mip level {level} outside 0..{LEVEL_VIEWS - 1}")
                return self.u32(level) if level else None
        return self.coord32(lod, ty)

    def guard_storage_mip(self, handle, level, dim="2D", arrayed=0, st=SF32):
        """Enter the write block only if the sampled view has the requested storage mip."""
        self.s.caps.add("ImageQuery")
        sampled, _ = self.load_image(handle, False, dim, arrayed, st)
        levels = self.op(SU32, "OpImageQueryLevels", sampled)
        limit = self.ext(SU32, "UMin", [levels, self.u32(LEVEL_VIEWS)])
        valid = self.op(SB, "OpULessThan", level, limit)
        write, done = self.new_block("mipwrite"), self.new_block("mipdone")
        self.cur.term = ("cond", valid, write.name, done.name)
        self.cur = write
        return done

    def write_cube(self, i, arrayed):
        """Write a cube texel at (x, y, face) in the selected mip level."""
        if arrayed: raise Unsupported("write of a cube array texture")
        level = self.storage_mip_level(i.args[4], i.extra["argty"][4])
        self.write_tex(i, ("Cube", 0), cube=True, level=level)

    def unpack_norm(self, i, kind, shape):
        """unpack_unorm4x8, unpack_snorm4x8, unpack_unorm2x16, unpack_snorm2x16 (to float or half): each field over 255, 127, 65535 or 32767, snorm at least -1. The quotient is
        rounded once: in double under INIX_AIR_DIV=wide (the runtime asks for it on devices that have doubles), else OpFDiv."""
        n, bits = (4, 8) if shape == "4x8" else (2, 16)
        den = float((1 << (bits - (kind == "snorm"))) - 1)
        st = self.sty(i.ty); x = self.val(i.args[0])
        if self.sty(i.extra["argty"][0]) != SU32: raise Unsupported(f"call {i.extra['callee']}")
        D = ("float", 64)
        parts = []
        for k in range(n):
            f = self.op(SU32, "OpBitFieldSExtract" if kind == "snorm" else "OpBitFieldUExtract", x, self.u32(k * bits), self.u32(bits))
            cvt = "OpConvertSToF" if kind == "snorm" else "OpConvertUToF"
            if DIV == "wide": q = self.op(SF32, "OpFConvert", self.op(D, "OpFDiv", self.op(D, cvt, f), self.s.c(D, den)))
            else: q = self.op(SF32, "OpFDiv", self.op(SF32, cvt, f), self.s.c(SF32, den))
            if kind == "snorm": q = self.ext(SF32, "FMax", [q, self.s.c(SF32, -1.0)])
            parts.append(q)
        r = self.op(("vec", n, SF32), "OpCompositeConstruct", *parts)
        self.vals[i.res] = r if st == ("vec", n, SF32) else self.op(st, "OpFConvert", r)

    def pack_norm(self, i, kind, shape):
        """pack_float_to_unorm4x8 and the other packs: each component clamped to [0, 1] ([-1, 1] for snorm), times 255, 127, 65535 or 32767, rounded to nearest even (as
        Apple converts to an 8-bit unorm attachment, snap_unorm8), the fields from the lowest bits up. The product is exact in double under INIX_AIR_DIV=wide."""
        n, bits = (4, 8) if shape == "4x8" else (2, 16)
        den = float((1 << (bits - (kind == "snorm"))) - 1)
        vt = self.sty(i.extra["argty"][0]); x = self.val(i.args[0])
        if vt[2] != SF32: x = self.op(("vec", n, SF32), "OpFConvert", x)
        D = ("float", 64) if DIV == "wide" else SF32
        r = self.u32(0)
        for k in range(n):
            e = self.op(SF32, "OpCompositeExtract", x, str(k))
            e = self.ext(SF32, "NClamp", [e, self.s.c(SF32, -1.0 if kind == "snorm" else 0.0), self.s.c(SF32, 1.0)])
            if D != SF32: e = self.op(D, "OpFConvert", e)
            q = self.op(D, "OpFMul", e, self.s.c(D, den)); self.s.annot.append(f"OpDecorate {q} NoContraction")
            q = self.ext(D, "RoundEven", [q])
            f = self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpBitcast", self.op(("sint", 32), "OpConvertFToS", q)), self.u32((1 << bits) - 1))
            r = self.op(SU32, "OpBitwiseOr", r, self.op(SU32, "OpShiftLeftLogical", f, self.u32(k * bits)) if k else f)
        self.vals[i.res] = r

    def pack_rgb565(self, i):
        if i.ty != I16 or i.extra["argty"] != [("vec", 3, llparse.HALF)]:
            raise Unsupported("invalid signature for air.pack.unorm.rgb565.v3f16")
        x = self.val(i.args[0])
        zero, one, inf = (self.s.c(I16, bits) for bits in (0, 0x3c00, 0x7c00))
        fields = []
        for lane, (scale, shift) in enumerate(((31.0, 11), (63.0, 5), (31.0, 0))):
            h = self.op(F16, "OpCompositeExtract", x, str(lane))
            # An unsigned comparison rejects negative encodings and positive NaNs.
            # The remaining encodings increase with value, up to positive infinity.
            bits = self.op(I16, "OpBitcast", h)
            valid = self.op(SB, "OpULessThanEqual", bits, inf)
            bits = self.op(I16, "OpSelect", valid, bits, zero)
            bits = self.ext(I16, "UMin", [bits, one])
            v = self.op(SF32, "OpFConvert", self.op(F16, "OpBitcast", bits))
            # Float32 holds the exact product of a half value and either scale.
            v = self.op(SF32, "OpFMul", v, self.s.c(SF32, scale))
            q = self.op(SU32, "OpConvertFToU", self.ext(SF32, "RoundEven", [v]))
            fields.append(self.op(SU32, "OpShiftLeftLogical", q, self.u32(shift)) if shift else q)
        rgb = self.op(SU32, "OpBitwiseOr", fields[0], fields[1])
        rgb = self.op(SU32, "OpBitwiseOr", rgb, fields[2])
        self.vals[i.res] = self.op(I16, "OpUConvert", rgb)

    def setup_imageblock(self, t, metadata, tags, param):
        """One explicit colour field per pixel, in a compute workgroup."""
        if self.stage != "kernel" or tags[:2] != ["air.imageblock", "explicit"] or t != ("struct", (("ptr", 4),), False):
            raise Unsupported("argument kind air.imageblock (requires an explicit compute layout)")
        if param in self.used_locals():
            raise Unsupported("direct use of an explicit imageblock argument")
        fields = md_list(self.m, metadata["air.struct_type_info"]) if "air.struct_type_info" in metadata else []
        layout = {"half4": (8, llparse.HALF), "float4": (16, llparse.FLOAT)}
        if len(fields) != 5 or fields[3][0] != "str" or fields[3][1] not in layout:
            raise Unsupported("explicit imageblock requires one half4 or float4 field")
        size, elem = layout[fields[3][1]]
        if fields[:3] != [("int", 0), ("int", size), ("int", 0)] or metadata.get("air.imageblock_data_size") != ("int", size):
            raise Unsupported("unsupported explicit imageblock field layout")
        self.imageblock = ("vec", 4, elem)
        self.refl.append("imageblock")

    def setup_implicit_tile_imageblock(self, t, metadata, param):
        if not self.allow_implicit_tile_imageblock:
            raise Unsupported("implicit tile imageblock requires offline translation opt-in")
        if self.stage != "kernel" or self.f.ret != llparse.VOID or t != ("struct", (("ptr", 4),), False):
            raise Unsupported("implicit tile imageblock requires a void kernel with an imageblock handle")
        if param in self.used_locals():
            raise Unsupported("direct use of an implicit tile imageblock argument")
        fields = md_list(self.m, metadata["air.struct_type_info"]) if "air.struct_type_info" in metadata else []
        if (len(fields) != 7 or fields[:4] != [("int", 0), ("int", 8), ("int", 0), ("str", "half4")]
                or fields[4][0] != "str" or fields[5:] != [("str", "air.render_target"), ("int", 0)]
                or metadata.get("air.arg_type_align_size") != ("int", 8)):
            raise Unsupported("implicit tile imageblock requires one half4 field for colour attachment zero")

        calls = {i.extra["callee"] for _, insts in self.f.blocks for i in insts if i.op == "call"}
        access = [direction for direction in ("load", "store")
                  if f"air.{direction}.implicit_imageblock.v4f16" in calls]
        if len(access) != 1:
            raise Unsupported("implicit tile imageblock requires load-only or store-only half4 access")
        self.implicit_tile_access = access[0]

    def tile_workgroup_collectives(self):
        """Use workgroup barriers only when every invocation reaches the collective block."""
        blocks = dict(self.f.blocks)
        calls = [(name, i) for name, insts in self.f.blocks for i in insts if i.op == "call"]
        collectives = [(name, i) for name, i in calls if i.extra["callee"].startswith(("air.simd", "air.quad"))]
        sites = {name for name, _ in collectives}
        if len(sites) != 1:
            return 0
        site, = sites
        sizes = {i.res for _, i in calls
                 if i.extra["callee"] in ("air.get_simdgroup_size.i16", "air.get_simdgroup_size.i32")}
        widths = set()
        float2 = ("vec", 2, llparse.FLOAT)
        half4 = ("vec", 4, llparse.HALF)
        for _, i in collectives:
            callee = i.extra["callee"]
            types = i.extra["argty"]
            if callee == "air.simd_sum.v2f32" and i.ty == float2 and types == [float2]:
                widths.add(32)
            elif (callee == "air.simd_shuffle_and_fill_down.v4f16" and i.ty == half4
                  and types == [half4, half4, I16, I16]
                  and i.args[3][0] == "local" and i.args[3][1] in sizes):
                widths.add(32)
            elif (callee in ("air.quad_shuffle_xor.v2f32", "air.quad_shuffle_xor.v4f16")
                  and i.ty in (float2, half4) and types == [i.ty, I16] and i.args[1][0] == "const"):
                widths.add(4)
            else:
                return 0
        if len(widths) != 1:
            return 0
        width, = widths
        simd_tags = {"air.thread_index_in_simdgroup", "air.threads_per_simdgroup",
                     "air.simdgroup_index_in_threadgroup", "air.simdgroups_per_threadgroup"}
        quad_tags = {"air.thread_index_in_quadgroup", "air.quadgroup_index_in_threadgroup"}
        tags = {info[0] for info in self.arg_info.values()}
        if (width == 4 and tags & simd_tags) or (width == 32 and tags & quad_tags):
            return 0
        if width == 4 and sizes:
            return 0

        successors = {name: insts[-1].extra.get("targets", []) for name, insts in self.f.blocks}
        if any(insts[-1].op not in ("br", "condbr", "ret") for insts in blocks.values()):
            return 0
        if site in successors[site]:
            term = blocks[site][-1]
            if term.op != "condbr" or not self.tile_uniform_self_loop(site, term.args[0], successors):
                return 0
            successors[site] = [target for target in successors[site] if target != site]
        try:
            order = tuple(TopologicalSorter(successors).static_order())
        except CycleError:
            return 0
        reaches_site = {site}
        for name in order:
            targets = successors[name]
            if targets and all(target in reaches_site for target in targets):
                reaches_site.add(name)
        return width if self.f.blocks[0][0] in reaches_site else 0

    def tile_uniform_self_loop(self, site, condition, successors):
        """Accept loop tests that depend only on constants and loop-local integer induction."""
        predecessors = [name for name, targets in successors.items() if name != site and site in targets]
        if len(predecessors) != 1:
            return False
        defs = {i.res: i for name, insts in self.f.blocks if name == site for i in insts if i.res}
        seen = set()

        def uniform(value):
            if value[0] == "const":
                return True
            if value[0] != "local" or value[1] not in defs:
                return False
            i = defs[value[1]]
            if i.res in seen:
                return True
            seen.add(i.res)
            if i.op == "phi":
                incoming = dict(zip(i.extra["blocks"], i.args))
                return (set(incoming) == {site, predecessors[0]} and incoming[predecessors[0]][0] == "const"
                        and uniform(incoming[site]))
            return i.op in ("add", "sub", "icmp") and all(uniform(arg) for arg in i.args)

        return uniform(condition)

    def allocate_tile_collective_scratch(self):
        width = self.tile_collective_width
        x, y, _ = self.wg_size()[0]
        count = self.s.id("tile_scratch_count")
        self.s.decl.append(f"{count} = OpSpecConstantOp {self.s.t(SU32)} IMul {x} {y}")
        words = ("vec", 2, SU32)
        self.tile_scratch = self.s.var("Workgroup", ("array", count, words), "tile_scratch")
        self.refl.append(f"implicit_tile_scratch {width} 8")
        self.tile_local_index = self.op(SU32, "OpLoad", self.builtin("LocalInvocationIndex", SU32))
        if width == 4:
            xyz = ("vec", 3, SU32)
            local = self.op(xyz, "OpLoad", self.builtin("LocalInvocationId", xyz))
            self.tile_local_xy = tuple(self.op(SU32, "OpCompositeExtract", local, str(k)) for k in range(2))

    def tile_subgroup_value(self, builtin):
        if self.tile_collective_width == 4:
            x, y = self.tile_local_xy
            lo_x = self.op(SU32, "OpBitwiseAnd", x, self.u32(1))
            lo_y = self.op(SU32, "OpBitwiseAnd", y, self.u32(1))
            return self.op(SU32, "OpIAdd", lo_x, self.op(SU32, "OpShiftLeftLogical", lo_y, self.u32(1)))
        if builtin == "SubgroupSize":
            return self.u32(32)
        if builtin == "SubgroupId":
            return self.op(SU32, "OpShiftRightLogical", self.tile_local_index, self.u32(5))
        if builtin == "NumSubgroups":
            x, y, _ = self.wg_size()[0]
            count = self.op(SU32, "OpIMul", x, y)
            return self.op(SU32, "OpShiftRightLogical", count, self.u32(5))
        return self.op(SU32, "OpBitwiseAnd", self.tile_local_index, self.u32(31))

    def tile_exchange(self, t, value, peer):
        """Publish all lane values and keep them until each peer read completes."""
        words = ("vec", 2, SU32)
        ptr = ("ptr", "Workgroup", words)
        own = self.op(ptr, "OpAccessChain", self.tile_scratch, self.tile_local_index)
        self.e(f"OpStore {own} {self.op(words, 'OpBitcast', value)}")
        barrier = f"OpControlBarrier {self.u32(2)} {self.u32(2)} {self.u32(0x108)}"
        self.e(barrier)
        other = self.op(ptr, "OpAccessChain", self.tile_scratch, peer)
        result = self.op(words, "OpLoad", other)
        self.e(barrier)
        return self.op(t, "OpBitcast", result)

    def pass_samples_const(self):
        if not hasattr(self, "_samples"):
            k = self.s.id("samples")
            self.s.decl.append(f"{k} = OpSpecConstant {self.s.t(SU32)} 1")
            self.s.annot.append(f"OpDecorate {k} SpecId {SPEC_SAMPLES}")
            self._samples = k
        return self._samples

    def allocate_implicit_tile_imageblock(self):
        """Set 1, binding 0 holds a 2D array R16G16B16A16_UINT image with raw half bits.

        Bind the image in GENERAL layout with shaderStorageImageExtendedFormats.
        Array layer index corresponds to the MSAA sample index (layer 0 for 1x).
        The host stages colour attachment zero as half bits and synchronises it
        before reads and after writes. Dispatch one workgroup per tile in XY.
        The workgroup size and the dispatch group count both have Z equal to one.
        Specialise the tile width and height independently of the workgroup size.
        Pad edge tiles in the storage image. Copy only valid pixels back.
        Match Metal's subgroup width and use complete subgroups in each workgroup.
        """
        direction = "read" if self.implicit_tile_access == "load" else "write"
        self.refl.append(f"implicit_tile_imageblock 0 {direction} 1 0 rgba16ui")
        self.s.caps.add("StorageImageExtendedFormats")
        self.tile_image_type = ("formatted_image", SU32, "Rgba16ui", 1)
        image = self.s.var("UniformConstant", self.tile_image_type, "tileimage")
        access = "NonWritable" if direction == "read" else "NonReadable"
        self.s.annot += [f"OpDecorate {image} DescriptorSet 1", f"OpDecorate {image} Binding 0",
                         f"OpDecorate {image} {access}"]
        self.tile_image = self.op(self.tile_image_type, "OpLoad", image)
        xy = ("vec", 2, SU32)
        xyz = ("vec", 3, SU32)
        self.tile_extent = self.op(xy, "OpCompositeConstruct", *self.imageblock_dims())
        group = self.op(xyz, "OpLoad", self.builtin("WorkgroupId", xyz))
        group_xy = self.op(xy, "OpVectorShuffle", group, group, "0", "1")
        self.tile_origin = self.op(xy, "OpIMul", group_xy, self.tile_extent)
        if self.tile_collective_width:
            self.allocate_tile_collective_scratch()

    def tile_tg_base(self):
        if not hasattr(self, "_tile_tg_base"):
            xyz = ("vec", 3, SU32)
            group = self.op(xyz, "OpLoad", self.builtin("WorkgroupId", xyz))
            num_groups = self.op(xyz, "OpLoad", self.builtin("NumWorkgroups", xyz))
            gx = self.op(SU32, "OpCompositeExtract", group, "0")
            gy = self.op(SU32, "OpCompositeExtract", group, "1")
            nx = self.op(SU32, "OpCompositeExtract", num_groups, "0")
            tile_idx = self.op(SU32, "OpIAdd", self.op(SU32, "OpIMul", gy, nx), gx)
            tile_idx64 = self.op(SU64, "OpUConvert", tile_idx)
            base = self.table_entry(SLOT_TILE_TGMEM)
            stride = self.table_entry(SLOT_TILE_TGMEM_STRIDE)
            self._tile_tg_base = self.op(SU64, "OpIAdd", base, self.op(SU64, "OpIMul", tile_idx64, stride))
        return self._tile_tg_base

    def tile_quad_index(self, t):
        if t not in (I16, I32):
            raise Unsupported("implicit tile quad index requires ushort or uint")
        if self.tile_collective_width == 4:
            x, y = self.tile_local_xy
            qx = self.op(SU32, "OpShiftRightLogical", x, self.u32(1))
            qy = self.op(SU32, "OpShiftRightLogical", y, self.u32(1))
            stride = self.op(SU32, "OpShiftRightLogical", self.wg_size()[0][0], self.u32(1))
            row = self.op(SU32, "OpIMul", qy, stride)
            quad = self.op(SU32, "OpIAdd", row, qx)
            return self.op(self.sty(t), "OpUConvert", quad) if t == I16 else quad
        self.s.caps.add("GroupNonUniform")
        group = self.op(SU32, "OpLoad", self.builtin("SubgroupId", SU32))
        size = self.op(SU32, "OpLoad", self.builtin("SubgroupSize", SU32))
        lane = self.op(SU32, "OpLoad", self.builtin("SubgroupLocalInvocationId", SU32))
        index = self.op(SU32, "OpIAdd", self.op(SU32, "OpIMul", group, size), lane)
        quad = self.op(SU32, "OpShiftRightLogical", index, self.u32(2))
        return self.op(self.sty(t), "OpUConvert", quad) if t == I16 else quad

    def implicit_tile_imageblock_call(self, i):
        access = self.implicit_tile_access
        if not access or getattr(self, "in_ctor", False):
            raise Unsupported("implicit imageblock access without a tile imageblock argument")
        half4 = ("vec", 4, llparse.HALF)
        xy16 = ("vec", 2, I16)
        args = i.args
        types = [SU32, xy16, SU32, I16]
        if access == "store":
            types.insert(0, half4)
        if (i.extra["callee"] != f"air.{access}.implicit_imageblock.v4f16" or i.extra["argty"] != types
                or i.ty != (half4 if access == "load" else llparse.VOID)):
            raise Unsupported("unsupported implicit tile imageblock access signature")
        field, local_xy, selector, sample = args[-4:]
        if not all(self.imageblock_zero(operand) for operand in (field, selector)):
            raise Unsupported("implicit tile imageblock requires zero attachment and selector")

        xy = ("vec", 2, SU32)
        xyz = ("vec", 3, SU32)
        local_xy = self.op(xy, "OpUConvert", self.val(local_xy))
        inside = self.op(SB, "OpAll", self.op(("vec", 2, SB), "OpULessThan", local_xy, self.tile_extent))
        sample_id = self.op(SU32, "OpUConvert", self.val(sample))
        if not self.imageblock_zero(sample):
            sample_ok = self.op(SB, "OpULessThan", sample_id, self.pass_samples_const())
            inside = self.op(SB, "OpLogicalAnd", inside, sample_ok)
        coords_xy = self.op(xy, "OpIAdd", self.tile_origin, local_xy)
        coords = self.op(xyz, "OpCompositeConstruct", coords_xy, sample_id)
        u4 = ("vec", 4, SU32)
        if access == "load":
            result_ty = self.sty(half4)
            result = self.fvar(result_ty, "tilecolour")
            self.e(f"OpStore {result} {self.s.null(result_ty)}")
            with self.guard_write(inside):
                bits = self.op(u4, "OpImageRead", self.tile_image, coords)
                self.e(f"OpStore {result} {self.u4_to_h4(bits)}")
            self.vals[i.res] = self.op(result_ty, "OpLoad", result)
        else:
            active = self.active_invocation()
            if active is not None:
                inside = self.op(SB, "OpLogicalAnd", inside, active)
            with self.guard_write(inside):
                bits = self.op(("vec", 4, I16), "OpBitcast", self.val(args[0]))
                value = self.op(u4, "OpUConvert", bits)
                self.e(f"OpImageWrite {self.tile_image} {coords} {value}")

    def imageblock_dims(self):
        dims = []
        for axis in range(2):
            dim = self.s.id("ibdim")
            self.s.decl.append(f"{dim} = OpSpecConstant {self.s.t(SU32)} 1")
            self.s.annot.append(f"OpDecorate {dim} SpecId {SPEC_IMAGEBLOCK + axis}")
            dims.append(dim)
        return dims

    def allocate_imageblock(self):
        self.imageblock_origin_calls = set()
        dims = self.imageblock_dims()
        self.imageblock_width = dims[0]
        pixels = self.imageblock_pixels = self.s.id("ibpixels")
        self.s.decl.append(f"{pixels} = OpSpecConstantOp {self.s.t(SU32)} IMul {' '.join(dims)}")
        words = self.imageblock_words = self.s.id("ibwords")
        stride = self.u32(size_align(self.imageblock)[0] // 4)
        self.s.decl.append(f"{words} = OpSpecConstantOp {self.s.t(SU32)} IMul {pixels} {stride}")
        self.imageblock_var = self.s.var("Workgroup", ("array", words, SU32), "ib")
        if self.discarded:
            self.imageblock_valid = self.s.var("Workgroup", ("array", pixels, SU32), "ibvalid")
            lane = self.op(SU32, "OpLoad", self.builtin("LocalInvocationIndex", SU32))
            ids, _ = self.wg_size()
            step = self.op(SU32, "OpIMul", self.op(SU32, "OpIMul", ids[0], ids[1]), ids[2])

            def clear(pixel):
                self.e(f"OpStore {self.imageblock_valid_ptr(pixel)} {self.u32(0)}")

            self.imageblock_init = self.counted_loop(lane, step, pixels, clear)
            self.e(f"OpControlBarrier {self.u32(2)} {self.u32(2)} {self.u32(0x108)}")

    def imageblock_valid_ptr(self, pixel):
        return self.op(("ptr", "Workgroup", SU32), "OpAccessChain", self.imageblock_valid, pixel)

    def imageblock_valid_at_offset(self, offset):
        pixel = self.op(SU32, "OpUDiv", offset, self.u32(size_align(self.imageblock)[0]))
        if self.contained():
            pixel = self.wrap_index(pixel, self.imageblock_pixels)
        return self.imageblock_valid_ptr(pixel)

    @staticmethod
    def imageblock_zero(a):
        if a[0] != "const": return False
        if a[2] == "zero": return True
        if a[2] in ("int", "bool"): return a[3] == 0
        if a[2] == "splat": return Tx.imageblock_zero(a[3])
        return a[2] == "vec" and all(Tx.imageblock_zero(lane) for lane in a[3])

    def imageblock_offset(self, x, y):
        row = self.op(SU32, "OpIMul", y, self.imageblock_width)
        pixel = self.op(SU32, "OpIAdd", row, x)
        return self.op(SU32, "OpIMul", pixel, self.u32(size_align(self.imageblock)[0]))

    def imageblock_data(self, i):
        xy = ("vec", 2, ("int", 16))
        if getattr(self, "in_ctor", False) or i.extra["argty"] != [xy, ("int", 32), ("int", 16)] or i.ty != ("ptr", 4) or not all(self.imageblock_zero(a) for a in i.args[1:]):
            raise Unsupported("imageblock_data requires field and sample zero")
        if self.imageblock_zero(i.args[0]): self.imageblock_origin_calls.add(i.res)
        coord = self.coord32(i.args[0], xy)
        x, y = [self.op(SU32, "OpCompositeExtract", coord, str(axis)) for axis in range(2)]
        self.vals[i.res] = self.imageblock_offset(x, y)

    def write_imageblock(self, i):
        """Copy a rectangular slice from pixel zero to a texture mip. One invocation issues this call."""
        args = i.args
        xy = ("vec", 2, ("int", 16))
        half = self.imageblock[2] == llparse.HALF
        suffix = "v4f16" if half else "v4f32"
        types = [("ptr", 1), ("ptr", 4), ("int", 1), xy, xy, xy, ("int", 16), ("int", 1), ("int", 32)]
        if i.extra["callee"] != f"air.write_imageblock_slice_to_texture_2d.i16.{suffix}" or i.extra["argty"] != types or i.ty != llparse.VOID:
            raise Unsupported("unsupported imageblock slice write signature")
        if args[2] != ("const", ("int", 1), "bool", True) or not all(self.imageblock_zero(args[j]) for j in (3, 7)):
            raise Unsupported("imageblock slice write requires zero source origin and sample")
        if self.kind_of(args[1]) != "imageblock" or args[1][1] not in self.imageblock_origin_calls:
            raise Unsupported("imageblock slice write requires an imageblock_data pointer at pixel zero")
        if args[8] not in (("const", ("int", 32), "int", 2), ("const", ("int", 32), "int", 3)):
            raise Unsupported("unsupported imageblock slice write access flags")
        v2 = ("vec", 2, SU32)
        extent, destination = [self.coord32(args[j], xy) for j in (4, 5)]
        width, height = [self.op(SU32, "OpCompositeExtract", extent, str(axis)) for axis in range(2)]
        count = self.op(SU32, "OpIMul", width, height)
        handle = self.val(args[0])
        level = self.storage_mip_level(args[6], types[6])
        done = self.guard_storage_mip(handle, level) if level is not None else None
        image, _ = self.load_image(handle, True, level=level)

        def copy_pixel(index):
            x = self.op(SU32, "OpUMod", index, width)
            y = self.op(SU32, "OpUDiv", index, width)
            pixel = self.op(v2, "OpCompositeConstruct", x, y)
            coord = self.op(v2, "OpIAdd", destination, pixel)
            offset = self.imageblock_offset(x, y)
            valid = None
            if self.discarded:
                # The lane issuing the slice copy can be discarded. Each source pixel supplies its own mask.
                written = self.op(SU32, "OpLoad", self.imageblock_valid_at_offset(offset))
                valid = self.op(SB, "OpINotEqual", written, self.u32(0))
            with self.guard_write(valid):
                value = self.mem_load("imageblock", offset, self.imageblock, size_align(self.imageblock)[1])
                if half: value = self.op(("vec", 4, SF32), "OpFConvert", value)
                self.e(f"OpImageWrite {image} {coord} {self.storage_colour(handle, value, True)}")

        self.counted_loop(self.u32(0), self.u32(1), count, copy_pixel)
        if done is not None:
            self.cur.term = ("br", done.name)
            self.cur = done

    def imageblock_arg(self, idx, t):
        """An imageblock argument under a function constant (MPSImage's lanczos and dogConv kernels, imageblock<MPSImageBlockData> under isLossyCompressed). Imageblocks are
        Apple GPU tile memory, which this runtime does not have. The function uses the argument only where the constant is true, so the translation leaves those uses
        undefined (imageblock_data gives address 0, writes of the imageblock to a texture do nothing), and the reflection line `imageblockfc INDEX` makes the runtime
        refuse the function when that constant is given as true. An imageblock outside a function constant is refused."""
        pref = getattr(self, "arg_fcpred", {}).get(idx)
        if self.imageblock or self.implicit_tile_access: return self.s.undef(self.sty(t))
        pnode = (self.m.md[int(pref[1])] if pref[0] == "ref" else pref[1]) if pref else None
        if not pnode or len(pnode) < 3 or pnode[2][0] != "str": raise Unsupported("argument kind air.imageblock")
        bit = self.fc_bit(pnode[0][1]) if pnode[0][0] == "global" else None
        if bit is None: raise Unsupported(f"imageblock under the predicate {pnode[2][1]}, which is not one bit of a function constant")
        line = f"imageblockfc {bit[0]} {bit[1]}"
        if line not in self.refl: self.refl.append(line)
        self._imageblock_fc = True
        return self.s.undef(self.sty(t))

    def fc_bit(self, gname):
        """(constant index, bit) when the predicate global GNAME is one bit of a function constant: the constant itself (a bool, bit 0), or what a static initialiser
        stores there from it through shifts, masks with 1, truncations, extensions and normalize_function_constant_predicate (MPSImage: bit 8 of kMPSUserConstant)."""
        if gname in self.fc: return (self.fc[gname][0], 0) if self.fc[gname][2] == "bool" else None
        insts = {}
        store = None
        for fn in self.ctors:
            for _, b in self.m.funcs[fn].blocks:
                for i in b:
                    if i.res is not None: insts[i.res] = i
                    if i.op == "store" and i.args[1] == ("global", gname): store = i.args[0]
        shift, masked = 0, False
        op = store
        while op is not None and op[0] == "local" and op[1] in insts:
            i = insts[op[1]]
            if i.op in ("trunc", "zext") or (i.op == "call" and i.extra["callee"].startswith("air.normalize_function_constant_predicate.")): op = i.args[0]; continue
            if i.op in ("and", "lshr") and i.args[1][0] == "const" and i.args[1][2] == "int":
                if i.op == "and":
                    if i.args[1][3] != 1 or masked: return None
                    masked = True
                else:   # walking back from the stored value: the mask with 1 comes first, then the shifts under it
                    if not masked: return None
                    shift += i.args[1][3]
                op = i.args[0]; continue
            if i.op == "load" and i.args[0][0] == "global" and i.args[0][1] in self.fc:
                ix, nm, ty = self.fc[i.args[0][1]]
                return (ix, shift) if masked or ty == "bool" else None
            return None
        return None

    def fc_selector_store(self, gname):
        """Find the selector's sole constructor store and the blocks that define its value."""
        selector = ("global", gname)

        def references_selector(value):
            return value == selector or (
                isinstance(value, (tuple, list)) and any(references_selector(item) for item in value)
            )

        # LLVM's retention lists do not make the address available to shader code.
        if any(references_selector(g["init"]) for name, g in self.m.globals.items()
               if name not in ("llvm.used", "llvm.compiler.used")):
            return None
        store = None
        for fn, func in self.m.funcs.items():
            for _, block in func.blocks:
                for inst in block:
                    if inst.op == "load" and inst.args[0] == selector:
                        continue
                    if inst.op == "store" and inst.args[1] == selector:
                        if (inst.extra.get("ptr_cast") or store is not None or self.ctors.count(fn) != 1
                                or references_selector(inst.args[0])):
                            return None
                        store = func.blocks, inst.args[0]
                    elif any(references_selector(op) for op in inst.args):
                        return None
        return store

    def fc_defined_global(self, insts, condition):
        i = insts.get(condition[1]) if condition[0] == "local" else None
        if (i is not None and i.op == "call" and i.extra["callee"] == "air.is_function_constant_defined"
                and i.args[0][0] == "global"):
            return i.args[0][1]
        return None

    def fc_select(self, insts, store):
        """Match a stored integer function constant C or `is_function_constant_defined(@C) ? C : default`.

        Return the constant index and the default. A direct load of C has a default of zero.
        """
        def fcload(op):
            i = insts.get(op[1]) if op and op[0] == "local" else None
            if i is not None and i.op == "load" and i.args[0][0] == "global" and i.args[0][1] in self.fc and self.fc[i.args[0][1]][2] in ("int", "uint", "short", "ushort", "char", "uchar"): return i.args[0][1]
            return None
        g = fcload(store)
        if g is not None: return self.fc[g][0], 0
        i = insts.get(store[1]) if store and store[0] == "local" else None
        if i is None or i.op != "select" or i.args[2][0] != "const" or i.args[2][2] != "int": return None
        g = fcload(i.args[1])
        if g is None or self.fc_defined_global(insts, i.args[0]) != g: return None
        return self.fc[g][0], int(i.args[2][3])

    def fc_lane_mask(self, insts, value):
        """Match a colour index stored as (uint4[lane] >> shift) & mask."""
        def operand(op, opcode, ty):
            inst = insts.get(op[1]) if op[0] == "local" else None
            return inst.args if inst is not None and inst.op == opcode and inst.ty == ty else None

        def literal(op):
            return op[3] if op[0] == "const" and op[2] == "int" else -1

        masked = operand(value, "and", SU32)
        if masked is None or not 0 < (mask := literal(masked[1])) < 8:
            return None
        shifted = operand(masked[0], "lshr", SU32)
        if shifted is None or not 0 <= (shift := literal(shifted[1])) < 32:
            return None
        extracted = operand(shifted[0], "extractelement", SU32)
        if extracted is None or not 0 <= (lane := literal(extracted[1])) < 4:
            return None
        loaded = operand(extracted[0], "load", ("vec", 4, SU32))
        if loaded is None or loaded[0][0] != "global":
            return None
        constant = self.fc.get(loaded[0][1])
        if constant is None or constant[2] != "uint4":
            return None
        if (mask << shift) >= 1 << 32:
            return None
        return constant[0], lane, shift, mask

    def mixed_colour_outputs(self, members):
        """Match two typed outputs with the same location selector and complementary range predicates."""
        if len(members) != 2 or len(self.outs) != 2 or any(
                len(out) < 4 or out[0] != ("str", "air.function_constant")
                or out[1][0] not in ("ref", "tuple")
                or out[2] != ("str", "air.render_target") or out[3][0] != "global"
                for out in self.outs):
            return None
        types = [t for t, _ in members]
        float_type, uint_type = ("vec", 4, llparse.HALF), ("int", 16)
        if types not in ([float_type, uint_type], [uint_type, float_type]):
            return None
        float_index = types.index(float_type)
        if md_kv(self.outs[1 - float_index][2:])[0].get("air.arg_type_name") != ("str", "ushort"):
            return None

        def stored(g):
            store = self.fc_selector_store(g)
            if store is None or len(store[0]) != 1:
                return {}, None
            blocks, value = store
            return {i.res: i for i in blocks[0][1] if i.res is not None}, value

        locations = [self.fc_lane_mask(insts, value) if value is not None else None
                     for insts, value in (stored(out[3][1]) for out in self.outs)]
        if locations[0] is None or locations[0] != locations[1]:
            return None

        predicates = []
        for out in self.outs:
            node = md_list(self.m, out[1])
            if (len(node) != 3 or node[0][0] != "global" or node[1] != ("str", "bool")
                    or self.m.globals.get(node[0][1], {}).get("ty") != I8):
                return None
            insts, value = stored(node[0][1])
            norm = insts.get(value[1]) if value and value[0] == "local" else None
            if (norm is None or norm.op != "call" or norm.ty != I8 or len(norm.args) != 1
                    or norm.extra["callee"] != "air.normalize_function_constant_predicate.i8"
                    or norm.extra["argty"] != [I8]):
                return None
            predicates.append((insts, norm.args[0]))

        insts, value = predicates[float_index]
        opposite = insts.get(value[1]) if value[0] == "local" else None
        uint_insts, uint_pred = predicates[1 - float_index]
        if (insts != uint_insts or opposite is None or opposite.op != "xor" or opposite.ty != I8
                or opposite.args != [uint_pred, ("const", I8, "int", 1)]):
            return None
        byte = insts.get(uint_pred[1]) if uint_pred[0] == "local" else None
        if byte is None or byte.op != "zext" or byte.ty != I8 or byte.extra["src"] != I1:
            return None
        cond = byte.args[0]
        cmp = insts.get(cond[1]) if cond[0] == "local" else None
        if (cmp is None or cmp.op != "icmp" or cmp.extra["pred"] != "ult"
                or cmp.extra["src"] != SU32 or cmp.args[1][:3] != ("const", SU32, "int")):
            return None
        value, limit = cmp.args
        add = insts.get(value[1]) if value[0] == "local" else None
        if (add is None or add.op != "add" or add.ty != SU32 or "nuw" in add.extra["flags"]
                or add.args[1][:3] != ("const", SU32, "int")):
            return None
        start = -add.args[1][3]
        field = self.fc_lane_mask(insts, add.args[0])
        if field is None or not 0 <= start < start + limit[3] <= field[3] + 1:
            return None
        return float_index, locations[0], (*field, start, limit[3])

    def emit_mixed_colour(self, members, layout):
        float_index, location, field = layout
        integer, loc = self.colour_variant
        self.mixed_colour = location, field
        _, value = members[1 - float_index if integer else float_index]
        if integer:
            ty = SU32
            value = self.op(ty, "OpUConvert", value)
        else:
            ty = ("vec", 4, SF32)
            value = self.snap_unorm8(ty, self.op(ty, "OpFConvert", value), loc)
        var = self.s.var("Output", ty, "rt")
        self.s.annot.append(f"OpDecorate {var} Location {loc}")
        self.e(f"OpStore {var} {value}")

    def render_target_fc(self, locop, t, v):
        """10.INIX-719: a colour output whose index is a function constant. SPIR-V locations are fixed, so the value goes to every location 0-7 and the reflection line
        `rtfc INDEX DEFAULT` lets the runtime turn off the colour writes of every attachment but the one the constant names (inixmtl.c: render_variant). No blending
        in the shader on this path; each location snaps to unorm8 as its attachment asks (SPEC_UNORM8X)."""
        store = self.fc_selector_store(locop[1]) if locop[0] == "global" else None
        if store is None: raise Unsupported("render target index from a function constant expression")
        blocks, value = store
        insts = {i.res: i for _, block in blocks for i in block if i.res is not None}
        sel = self.fc_select(insts, value)
        locations = range(8)
        if sel is None:
            lane_mask = self.fc_lane_mask(insts, value) if len(blocks) == 1 else None
            if lane_mask is None: raise Unsupported("render target index from a function constant expression")
            index, lane, shift, mask = lane_mask
            locations = [loc for loc in locations if loc & mask == loc]
            for output in self.outs:
                if output[0] == ("str", "air.function_constant"):
                    output = output[2:]
                if output[0] == ("str", "air.render_target") and fixed_render_target_location(output[1]) in locations:
                    raise Unsupported("function-constant colour index overlaps a fixed output")
            reflection = f"rtfclane {index} {lane} {shift} {mask}"
        else:
            reflection = f"rtfc {sel[0]} {sel[1]}"
        if any(r.startswith(("rtfc ", "rtfclane ")) for r in self.refl):
            raise Unsupported("two colour outputs indexed by function constants")
        ot = self.sty(t); et = ot[2] if ot[0] == "vec" else ot
        if et[0] == "float":
            wide = ("vec", ot[1], SF32) if ot[0] == "vec" else SF32
            if et != SF32: v = self.op(wide, "OpFConvert", v)
            ot = wide
        for loc in locations:
            w = self.snap_unorm8(ot, v, loc) if et[0] == "float" else v
            var = self.s.var("Output", ot, "rt"); self.s.annot.append(f"OpDecorate {var} Location {loc}")
            self.e(f"OpStore {var} {w}")
        self.refl.append(reflection)

    def stencil_output(self, t, v):
        """[[stencil]] fragment output: FragStencilRefEXT (VK_EXT_shader_stencil_export). The runtime has no stencil attachment, so the value goes nowhere, as on Metal without one;
        the reflection line `stencil` lets the runtime refuse the function on a device without the extension."""
        s = self.s; s.caps.add("StencilExportEXT"); s.exts.add("SPV_EXT_shader_stencil_export")
        st = self.sty(t)
        if st != SU32: v = self.op(SU32, "OpUConvert", v)
        var = s.var("Output", ("sint", 32), "stencil"); s.annot.append(f"OpDecorate {var} BuiltIn FragStencilRefEXT")
        if "stencil" not in self.refl: self.refl.append("stencil")
        return var, self.op(("sint", 32), "OpBitcast", v)

    def attachment_value(self, r, t):
        """An attachment's float4 as the argument's type: the first components (float, half, a vector of 1-4), half rounded from float."""
        st = self.sty(t); n = st[1] if st[0] == "vec" else 1; et = st[2] if st[0] == "vec" else st
        if et[0] != "float": raise Unsupported(f"render_target read of type {t}")
        if n < 4: r = self.op(("vec", n, SF32), "OpVectorShuffle", r, r, *[str(j) for j in range(n)]) if n > 1 else self.op(SF32, "OpCompositeExtract", r, "0")
        return r if et == SF32 else self.op(st, "OpFConvert", r)

    def render_target_input_any(self, t, info):
        """A read of colour attachment k > 0, or of the attachment a function-constant expression picks (CoreRE's ProgrammableBlending functions). The runtime copies every colour
        attachment of the pass before the draw when the function declares SPEC_RTREADALL, into table slots SLOT_RTREADALL + k (see render_target_input)."""
        idx = info[2]
        if idx[0] not in ("int", "global"): raise Unsupported("render_target read with an index that is neither a number nor a function-constant expression")
        if idx[0] == "int" and not 0 <= idx[1] < 8: raise Unsupported(f"render_target read of attachment {idx[1]}")
        s = self.s
        if not hasattr(self, "_rtreadall"):
            i = s.id("rtreadall"); s.decl.append(f"{i} = OpSpecConstant {s.t(SU32)} 0"); s.annot.append(f"OpDecorate {i} SpecId {SPEC_RTREADALL}"); self._rtreadall = i
        fc = self.op(("vec", 4, SF32), "OpLoad", self.builtin("FragCoord", ("vec", 4, SF32)))
        xy = self.op(("vec", 2, SU32), "OpConvertFToU", self.op(("vec", 2, SF32), "OpVectorShuffle", fc, fc, "0", "1"))
        entry = self.table_entry(SLOT_RTREADALL + idx[1], None) if idx[0] == "int" else self.table_entry(SLOT_RTREADALL, idx[1])
        img, _ = self.load_image(entry, False, "2D", 0, SF32)
        r = self.op(("vec", 4, SF32), "OpImageFetch", img, xy, "Lod", self.u32(0))
        return self.attachment_value(r, t)

    def coord32(self, op, ty):
        """Texel coordinates as 32-bit integers (ushort coordinates are widened)."""
        st = self.sty(ty); v = self.val(op)
        et = st[2] if st[0] == "vec" else st
        if et[0] == "int" and et[1] != 32: v = self.op(("vec", st[1], SU32) if st[0] == "vec" else SU32, "OpUConvert", v)
        return v

    def write_tex(self, i, shape, cube=False, level=None):
        dim, arrayed = shape
        if dim == "Cube" and not cube: return self.write_cube(i, arrayed)
        a, at = i.args, i.extra["argty"]
        vi = 3 if arrayed or cube else 2
        v = self.val(a[vi]); vt = self.sty(at[vi]); c = i.extra["callee"]
        if vt == ("vec", 4, ("float", 16)): v = self.op(("vec", 4, SF32), "OpFConvert", v); st = SF32
        elif vt == ("vec", 4, SF32): st = SF32
        elif vt in (("vec", 4, SU32), ("vec", 4, ("int", 16))) and (".u." in c or ".s." in c):
            st = SU32 if ".u." in c else ("sint", 32)
            if vt[2] == ("int", 16): v = self.op(("vec", 4, SU32), "OpUConvert" if st == SU32 else "OpSConvert", v)
            if st != SU32: v = self.op(("vec", 4, st), "OpBitcast", v)
        else: raise Unsupported(f"texel type {vt}")
        n = 2 if cube else DIM_N[dim]
        handle = self.val(a[0])
        done = self.guard_storage_mip(handle, level, dim, arrayed, st) if level is not None else None
        if st == SF32: v = self.storage_colour(handle, v, True)
        img, _ = self.load_image(handle, True, dim, arrayed, st, level=level)
        coord = self.coord32(a[1], at[1])
        if arrayed or cube: coord = self.coord_slice(coord, ("vec", n, SU32) if n > 1 else SU32, a[2], at[2], False)
        self.note_vertex_storage_write()
        self.e(f"OpImageWrite {img} {coord} {v}")
        if done is not None:
            self.cur.term = ("br", done.name)
            self.cur = done

    def storage_swizzle(self, handle, value, st):
        # Vulkan storage views use identity mappings. Bits 36..47 carry the
        # four Metal selectors XORed with RGBA identity (inixmtl.c).
        packed = self.op(SU32, "OpUConvert", self.op(SU64, "OpShiftRightLogical", handle, self.u64(36)))
        components = []
        for i in range(4):
            selector = self.op(SU32, "OpBitFieldUExtract", packed, self.u32(3 * i), self.u32(3))
            selector = self.op(SU32, "OpBitwiseXor", selector, self.u32(2 + i))
            # Metal enumerates zero, one, red, green, blue and alpha in order.
            index = self.op(SU32, "OpBitwiseAnd", self.op(SU32, "OpISub", selector, self.u32(2)), self.u32(3))
            component = self.op(st, "OpVectorExtractDynamic", value, index)
            is_colour = self.op(SB, "OpUGreaterThanEqual", selector, self.u32(2))
            is_one = self.op(SB, "OpIEqual", selector, self.u32(1))
            constant = self.op(st, "OpSelect", is_one, self.s.c(st, 1), self.s.c(st, 0))
            components.append(self.op(st, "OpSelect", is_colour, component, constant))
        return self.op(("vec", 4, st), "OpCompositeConstruct", *components)

    def storage_colour(self, handle, value, write):
        value = self.srgb_storage(handle, value, write)
        v4 = ("vec", 4, SF32)
        if write:
            mapped = self.op(v4, "OpVectorShuffle", value, value, "3", "1", "2", "3")
        else:
            zero = self.s.null(v4)
            mapped = self.op(v4, "OpVectorShuffle", zero, value, "0", "1", "2", "4")
        a8 = self.op(SU64, "OpBitwiseAnd", handle, self.u64(1 << 35))
        return self.op(v4, "OpSelect", self.op(SB, "OpINotEqual", a8, self.u64(0)), mapped, value)

    def srgb_storage(self, handle, v, encode):
        """10.INIX-715: Vulkan has no sRGB storage images. The runtime gives an sRGB texture that a shader writes a storage view in the unorm format of
        the same size and sets bit 33 of its handle (inixmtl.c: texture_handle). A write then encodes red, green and blue from linear to sRGB, and a
        read through the storage view decodes them, as Metal does for an sRGB texture; alpha is linear either way."""
        s = self.s; V3 = ("vec", 3, SF32); V4 = ("vec", 4, SF32)
        c3 = lambda x: s.composite(V3, [s.c(SF32, x)] * 3)
        rgb = self.op(V3, "OpVectorShuffle", v, v, "0", "1", "2")
        if encode:
            x = self.ext(V3, "FClamp", [rgb, c3(0.0), c3(1.0)])
            lo = self.op(V3, "OpFMul", x, c3(12.92))
            hi = self.op(V3, "OpFSub", self.op(V3, "OpFMul", self.ext(V3, "Pow", [x, c3(1.0 / 2.4)]), c3(1.055)), c3(0.055))
            sel = self.op(("vec", 3, SB), "OpFOrdLessThanEqual", x, c3(0.0031308))
        else:
            x = rgb
            lo = self.op(V3, "OpFDiv", x, c3(12.92))
            hi = self.ext(V3, "Pow", [self.op(V3, "OpFDiv", self.op(V3, "OpFAdd", x, c3(0.055)), c3(1.055)), c3(2.4)])
            sel = self.op(("vec", 3, SB), "OpFOrdLessThanEqual", x, c3(0.04045))
        conv = self.op(V3, "OpSelect", sel, lo, hi)
        conv4 = self.op(V4, "OpVectorShuffle", conv, v, "0", "1", "2", "6")
        bit = self.op(SU64, "OpBitwiseAnd", self.op(SU64, "OpShiftRightLogical", handle, self.u64(33)), self.u64(1))
        return self.op(V4, "OpSelect", self.op(SB, "OpINotEqual", bit, self.u64(0)), conv4, v)

    def tex_query(self, i, what, shape):
        """get_width/height/depth/array_size: OpImageQuerySizeLod on the sampled view; get_num_mip_levels: OpImageQueryLevels."""
        dim, arrayed = shape
        a, at = i.args, i.extra["argty"]
        self.s.caps.add("ImageQuery")
        img, _ = self.load_image(self.val(a[0]), False, dim, arrayed, SF32)
        rt = self.sty(i.ty)
        if what == "get_num_mip_levels":
            r = self.op(SU32, "OpImageQueryLevels", img)
        else:
            n = {"1D": 1, "2D": 2, "3D": 3, "Cube": 2}[dim] + arrayed
            lod = self.coord32(a[1], at[1]) if len(a) > 1 else self.s.c(SU32, 0)
            size = self.op(("vec", n, SU32) if n > 1 else SU32, "OpImageQuerySizeLod", img, lod)
            k = {"get_width": 0, "get_height": 1, "get_depth": 2, "get_array_size": n - 1}[what]
            if k >= n: raise Unsupported(f"{what} of a {dim} texture")
            r = self.op(SU32, "OpCompositeExtract", size, str(k)) if n > 1 else size
        if rt != SU32: r = self.op(rt, "OpUConvert", r)
        self.vals[i.res] = r

    def tex_lod(self, i, clamped, shape):
        """mo-4zvmmv: calculate_clamped_lod and calculate_unclamped_lod (texture, sampler, coordinates, access): OpImageQueryLod gives both, the level
        that an implicit sample reads (clamped by the sampler and by the levels of the view) and the computed level. Neither language takes the slice of
        an array texture. One difference stays: with a nearest mip filter Vulkan's clamped level is a whole number, and Metal's keeps its fraction."""
        dim, arrayed = shape
        a = i.args
        if not (len(a) == 4 and a[3][0] == "const"): raise Unsupported(f"call {i.extra['callee']}")
        self.require_derivatives("a level of detail query")
        self.s.caps.add("ImageQuery")
        img, imgty = self.load_image(self.val(a[0]), False, dim, arrayed, SF32)
        if a[1][0] == "global" and a[1][1] in self.csmp_state:
            smpl, pixel = self.const_sampler(a[1][1])
            if pixel: raise Unsupported("a level of detail query with a coord::pixel sampler")
        else: smpl = self.load_sampler(self.val(a[1]))
        si = self.nonuniform(self.op(("sampledimage", imgty), "OpSampledImage", img, smpl))
        r = self.op(("vec", 2, SF32), "OpImageQueryLod", si, self.val(a[2]))
        r = self.op(SF32, "OpCompositeExtract", r, "0" if clamped else "1")
        self.vals[i.res] = r if self.sty(i.ty) == SF32 else self.op(self.sty(i.ty), "OpFConvert", r)

    # ---- control flow -------------------------------------------------------------------------------------------------------------------------------------------------------
    def phi_stores(self, bname):
        for res, v in self.phi_edges.get(bname, ()):
            kind = self.kind.get(res)
            if v[0] == "const" and v[1][0] == "ptr" and v[2] in ("null", "zero", "undef", "poison"):
                val = self.s.null(self.sty(v[1], kind))
            else:
                val = self.to_gen(v, kind)
            self.e(f"OpStore {self.phivar[res]} {val}")

    def terminator(self, i, bname):
        if bname is None: return
        b = self.cur
        if i.op == "ret":
            if i.args: self.e(f"OpStore {self.retvar} {self.val(i.args[0])}")
            b.term = ("br", self.exit_name); return
        if i.op == "unreachable": b.term = ("unreachable",); return
        self.phi_stores(bname)
        if i.op == "br": b.term = ("br", self.block_prefix + i.extra["targets"][0]); return
        if i.op == "condbr":
            t, f = i.extra["targets"]
            if t == f: b.term = ("br", self.block_prefix + t)
            else: b.term = ("cond", self.val(i.args[0]), self.block_prefix + t, self.block_prefix + f)
            return
        raise Unsupported("switch")

    # ---- per-stage setup and epilogue ------------------------------------------------------------------------------------------------------------------------------------
    def mesh_setup(self):
        tag, d, tags, info = next(x for x in self.arg_info.values() if x[0] == "air.mesh")
        ti = md_list(self.m, d["air.mesh"]) if d["air.mesh"][0] in ("ref", "tuple") else None
        # !{!"air.mesh_type_info", !vertex-outputs, !primitive-outputs, i32 maxv, i32 maxp, !"air.triangle"}
        vouts = md_list(self.m, ti[1]); pouts = md_list(self.m, ti[2])
        if pouts: raise Unsupported("mesh primitive outputs")
        maxv, maxp, topo = ti[3][1], ti[4][1], ti[5][1]
        if topo != "air.triangle": raise Unsupported(f"mesh topology {topo}")
        if len(vouts) != 1 or md_kv(md_list(self.m, vouts[0]))[1][0] != "air.position": raise Unsupported("mesh vertex outputs other than the position")
        s = self.s
        s.caps.add("MeshShadingEXT"); s.exts.add("SPV_EXT_mesh_shader")
        v4 = ("vec", 4, SF32)
        self.mesh = {"maxv": maxv, "maxp": maxp,
                     "pos": s.var("Workgroup", ("array", maxv, v4), "mpos"),
                     "idx": s.var("Workgroup", ("array", 3 * maxp, SU32), "midx"),
                     "count": s.var("Workgroup", SU32, "mcount", s.null(SU32))}
        self.refl.append(f"mesh {maxv} {maxp} triangle")

    def object_setup(self):
        self.s.caps.add("MeshShadingEXT"); self.s.exts.add("SPV_EXT_mesh_shader")
        self.obj_grid = self.s.var("Workgroup", ("vec", 3, SU32), "ogrid", self.s.null(("vec", 3, SU32)))
        self.payload_var()

    def stage_store(self, what, index, v):
        p = self.op(("ptr", "Workgroup", ("vec", 4, SF32)), "OpAccessChain", self.mesh["pos"], index)
        self.e(f"OpStore {p} {v}")

    def epilogue(self):
        s = self.s; st = self.stage
        if st == "vertex": self.vertex_outputs(); self.cur.term = ("raw", "OpReturn")
        elif st == "fragment": self.fragment_outputs(); self.cur.term = ("raw", "OpReturn")
        elif st == "mesh": self.mesh_epilogue()
        elif st == "object":
            self.e(f"OpControlBarrier {self.u32(2)} {self.u32(2)} {self.u32(0x108)}")
            g = self.op(("vec", 3, SU32), "OpLoad", self.obj_grid)
            xs = [self.op(SU32, "OpCompositeExtract", g, str(j)) for j in range(3)]
            self.cur.term = ("raw", f"OpEmitMeshTasksEXT {' '.join(xs)} {self.payload_var()}")
        else: self.cur.term = ("raw", "OpReturn")

    def pred_value(self, pred):
        """A function-constant predicate (a program-scope byte the module's constructor sets) as a bool."""
        g = self.m.globals[pred]["ty"]
        pv = self.mem_load("global", self.u32(self.global_off[pred]), g, 1)
        return pv if self.sty(g) == SB else self.op(SB, "OpINotEqual", pv, self.s.c(self.sty(g), 0))

    def vertex_outputs(self):
        rt = self.f.ret
        if rt == llparse.VOID: return
        rv = self.op(self.sty(rt), "OpLoad", self.retvar)
        members = [(rt, rv)] if rt[0] != "struct" else [(m, self.op(self.sty(m), "OpCompositeExtract", rv, str(j))) for j, m in enumerate(rt[1])]
        if len(members) != len(self.outs): raise Unsupported("vertex outputs do not match the return type")
        point_size = None
        position = None
        layer = self.u32(0)
        layer_output = None
        for (t, v), o in zip(members, self.outs):
            pred = None
            if len(o) > 1 and o[0] == ("str", "air.function_constant"):   # an output that exists when a function constant (its predicate global) is true
                pref = o[1]; o = o[2:]
                pnode = self.m.md[int(pref[1])] if pref[0] == "ref" else pref[1]
                if not pnode or pnode[0][0] != "global" or pnode[0][1] not in self.global_off: raise Unsupported("vertex output under a function constant without a predicate")
                pred = pnode[0][1]
            d, tags = md_kv(o)
            if pred is not None and tags[0] not in ("air.viewport_array_index", "air.render_target_array_index", "air.clip_distance", "air.vertex_output", "air.point_size"):
                raise Unsupported(f"vertex output {tags[0]} under a function constant")
            if tags[0] == "air.clip_distance":
                # [[clip_distance]] float or float[N]: ClipDistance, an array of floats; without its function constant the output does not exist (0: nothing clipped)
                st = self.sty(t); n = st[1] if st[0] == "array" else 1
                if (st[2] if st[0] == "array" else st) != SF32: raise Unsupported(f"clip distance of type {t}")
                self.s.caps.add("ClipDistance")
                var = self.s.var("Output", ("array", n, SF32), "clip"); self.s.annot.append(f"OpDecorate {var} BuiltIn ClipDistance")
                pb = self.pred_value(pred) if pred is not None else None
                for k in range(n):
                    e = self.op(SF32, "OpCompositeExtract", v, str(k)) if st[0] == "array" else v
                    if pb is not None: e = self.op(SF32, "OpSelect", pb, e, self.s.c(SF32, 0.0))
                    self.e(f"OpStore {self.op(('ptr', 'Output', SF32), 'OpAccessChain', var, self.u32(k))} {e}")
                self.refl.append(f"clipdistances {n}")
                continue
            if tags[0] in ("air.viewport_array_index", "air.render_target_array_index"):
                bname = "ViewportIndex" if tags[0] == "air.viewport_array_index" else "Layer"
                self.s.caps.add("ShaderViewportIndex" if bname == "ViewportIndex" else "ShaderLayer")
                var = self.s.var("Output", SU32, "lay"); self.s.annot.append(f"OpDecorate {var} BuiltIn {bname}")
                if self.sty(t) != SU32: v = self.op(SU32, "OpUConvert", v)
                if pred is not None:   # without the constant the output does not exist: layer and viewport 0
                    v = self.op(SU32, "OpSelect", self.pred_value(pred), v, self.u32(0))
                if bname == "Layer":
                    layer, layer_output = v, var
                else:
                    self.e(f"OpStore {var} {v}")
                continue
            if tags[0] == "air.position":
                var = self.s.var("Output", self.sty(t), "pos")
                self.s.annot.append(f"OpDecorate {var} BuiltIn Position")
                position = var, v
                continue
            elif tags[0] == "air.point_size":
                if self.sty(t) != SF32: raise Unsupported(f"point size of type {t}")
                if pred is not None:
                    fallback = point_size if point_size is not None else self.s.c(SF32, 1.0)
                    v = self.op(SF32, "OpSelect", self.pred_value(pred), v, fallback)
                point_size = v
                continue
            elif tags[0] == "air.vertex_output":
                name = d["air.vertex_output"][1]
                self._out_loc = getattr(self, "_out_loc", -1) + 1   # placeholder; the runtime numbers the outputs at pipeline creation
                wt = vary32(self.sty(t))
                var = self.s.var("Output", wt, "vout"); self.s.annot.append(f"OpDecorate {var} Location {self._out_loc}")
                self.s.names.append(f'OpName {var} "inix.out.{name}"'); self.varyings.append(("out", name, var))
                if wt != self.sty(t): v = self.op(wt, vary_convert(wt), v)
            else: raise Unsupported(f"vertex output {tags[0]}")
            self.e(f"OpStore {var} {v}")
        if point_size is not None:
            var = self.s.var("Output", SF32, "psz")
            self.s.annot.append(f"OpDecorate {var} BuiltIn PointSize")
            self.e(f"OpStore {var} {point_size}")
        if position is not None:
            var, value = position
            if not self.patch:
                # A layered rate-map draw runs once per slice. Primitives on a
                # different layer are outside the clip volume in this draw.
                active_layer = self.pc_load(6, SU32)
                layered = self.op(SB, "OpINotEqual", active_layer, self.u32(0))
                matches = self.op(SB, "OpIEqual", active_layer, self.op(SU32, "OpIAdd", layer, self.u32(1)))
                clip = self.op(SB, "OpLogicalAnd", layered, self.op(SB, "OpLogicalNot", matches))
                xyzw = ("vec", 4, SF32)
                outside = self.s.composite(xyzw, [self.s.c(SF32, v) for v in (2.0, 0.0, 0.0, 1.0)])
                value = self.op(xyzw, "OpSelect", clip, outside, value)
                if layer_output is not None:
                    layer = self.op(SU32, "OpSelect", layered, self.u32(0), layer)
            self.e(f"OpStore {var} {value}")
        if layer_output is not None:
            self.e(f"OpStore {layer_output} {layer}")

    def output_options(self):
        """mo-4zvmmv: {output: (attachment, constant index, bit)} for the colour outputs that share an attachment, each under a function constant, as in a function that clears
        attachments of any type (int to float4 for each of them). Metal has the one whose constant is true. SPIR-V allows one variable for a location, so each gets a location of its
        own above the attachments, and the runtime keeps those that a pipeline turns on (`rtoption`; inixmtl.c: select_outputs)."""
        at = {}
        for k, o in enumerate(self.outs):
            pred = None
            if len(o) > 1 and o[0] == ("str", "air.function_constant"): pred, o = o[1], o[2:]
            loc = fixed_render_target_location(o[1]) if o[0] == ("str", "air.render_target") else None
            if loc is not None: at.setdefault(loc, []).append((k, pred))
        options = {}
        for loc, group in at.items():
            for k, pred in group if len(group) > 1 else ():
                node = md_list(self.m, pred) if pred is not None else None
                bit = self.fc_bit(node[0][1]) if node and node[0][0] == "global" else None
                if bit is None: raise Unsupported(f"outputs that share colour attachment {loc} and are not each under one bit of a function constant")
                options[k] = (loc, *bit)
        return options

    def fragment_outputs(self):
        rt = self.f.ret
        if rt == llparse.VOID: return
        rv = self.op(self.sty(rt), "OpLoad", self.retvar)
        members = [(rt, rv)] if rt[0] != "struct" else [(m, self.op(self.sty(m), "OpCompositeExtract", rv, str(j))) for j, m in enumerate(rt[1])]
        layout = self.mixed_colour_outputs(members)
        if layout is not None:
            self.emit_mixed_colour(members, layout)
            return
        options = self.output_options()
        for number, ((t, v), o) in enumerate(zip(members, self.outs)):
            pred = None
            if len(o) > 1 and o[0] == ("str", "air.function_constant"):
                # a colour output that exists when a function constant is true: written either way. Without the constant Metal has no such output, and a
                # pipeline then has no attachment there (or one whose contents the function leaves undefined), so the write changes nothing defined.
                pref = o[1]; o = o[2:]
                output = md_kv(o)[1][0]
                if output == "air.depth":
                    node = None
                    if pref[0] == "ref": node = self.m.md.get(int(pref[1]))
                    elif pref[0] == "tuple": node = pref[1]
                    if (not node or len(node) != 3 or node[0][0] != "global" or node[0][1] not in self.global_off
                            or node[1] != ("str", "bool") or node[2][0] != "str"
                            or self.m.globals[node[0][1]]["ty"] not in (I1, I8)):
                        raise Unsupported("conditional depth output requires a program-scope Boolean predicate")
                    pred = node[0][1]
                elif output == "air.sample_mask":   # 10.INIX-717: a sample mask that exists only under its constant: all samples kept without it
                    pnode = self.m.md[int(pref[1])] if pref[0] == "ref" else pref[1]
                    if not pnode or pnode[0][0] != "global" or pnode[0][1] not in self.global_off: raise Unsupported("sample_mask under a function constant without a predicate")
                    pred = pnode[0][1]
                elif output != "air.render_target": raise Unsupported(f"fragment output {output} under a function constant")
            d, tags = md_kv(o)
            if tags[0] == "air.sample_mask":   # 10.INIX-717: SampleMask, an array of words; Metal's mask is the first
                st = self.sty(t)
                if st != SU32: v = self.op(SU32, "OpUConvert" if st[0] == "int" else "OpBitcast", v)
                if pred is not None: v = self.op(SU32, "OpSelect", self.pred_value(pred), v, self.u32(0xFFFFFFFF))
                var = self.s.var("Output", ("array", 1, SU32), "smask"); self.s.annot.append(f"OpDecorate {var} BuiltIn SampleMask")
                self.e(f"OpStore {self.op(('ptr', 'Output', SU32), 'OpAccessChain', var, self.u32(0))} {v}"); continue
            if tags[0] == "air.render_target":
                loc = fixed_render_target_location(o[1])
                if loc is None:
                    self.render_target_fc(o[1], t, v); continue
                ot = self.sty(t); et = ot[2] if ot[0] == "vec" else ot
                if et[0] == "float":                      # half outputs widen, exactly, so the snap below works in float as Apple's conversion does
                    wide = ("vec", ot[1], SF32) if ot[0] == "vec" else SF32
                    if et != SF32: v = self.op(wide, "OpFConvert", v)
                    if loc == 0 and ot == ("vec", 4, et) and number not in options: self.shader_blend(et, v)
                    ot = wide; v = self.snap_unorm8(ot, v, loc)
                var = self.s.var("Output", ot, "rt")
                if number in options:
                    name = f"inix.option.{len(self.rt_options)}"; self.s.names.append(f'OpName {var} "{name}"')
                    self.s.annot.append(f"OpDecorate {var} Location {8 + len(self.rt_options)}"); self.rt_options.append((name, *options[number]))
                else: self.s.annot.append(f"OpDecorate {var} Location {loc}")
                if f"rendertarget {loc}" not in self.refl: self.refl.append(f"rendertarget {loc}")
            elif tags[0] == "air.depth":
                if t != llparse.FLOAT or getattr(self, "depth", False):
                    raise Unsupported("fragment depth requires one float output")
                if pred is not None:
                    if os.environ.get("INIX_AIR_CONDITIONAL_DEPTH") != "1":
                        raise Unsupported("conditional fragment depth requires runtime opt-in")
                    if d.get("air.depth_qualifier") != ("str", "air.any"):
                        raise Unsupported("conditional depth output requires the air.any qualifier")
                    # DepthReplacing applies to the whole entry point. Supply raster depth when the output is absent.
                    coord_ty = ("vec", 4, SF32)
                    coord = self.op(coord_ty, "OpLoad", self.builtin("FragCoord", coord_ty))
                    raster_depth = self.op(SF32, "OpCompositeExtract", coord, "2")
                    v = self.op(SF32, "OpSelect", self.pred_value(pred), v, raster_depth)
                    self.refl.append("conditional_depth")
                var = self.s.var("Output", SF32, "depth"); self.s.annot.append(f"OpDecorate {var} BuiltIn FragDepth"); self.depth = True
            elif tags[0] == "air.stencil": var, v = self.stencil_output(t, v)
            else: raise Unsupported(f"fragment output {tags[0]}")
            self.e(f"OpStore {var} {v}")

    def shader_blend(self, et, src):
        """Blending in the shader, as Apple's GPUs do it: the runtime turns it on (SPEC_SHBLEND) for a blended 8-bit unorm attachment when the device has fragment shader
        interlock, gives the attachment as a storage image (SLOT_BLENDIMG), and turns the hardware's colour writes off. The arithmetic is in the type of the function's
        output, as on the Mac (measured by the state cases of 4.INIX-617): a float output blends in float, exactly; a half output in half, each factor rounded to half,
        then one fused multiply-add on the source term rounded to half (or on the destination term when the destination factor is one), after the simplifications
        below. The runtime keeps the interlock
        instructions only in the pipeline that blends (see strip_interlock in inixmtl.c), so other pipelines pay nothing for them."""
        s = self.s; v4f = ("vec", 4, SF32); P = et; vP = ("vec", 4, P)
        sb = s.id("shblend"); s.decl.append(f"{sb} = OpSpecConstant {s.t(SU32)} 0"); s.annot.append(f"OpDecorate {sb} SpecId {SPEC_SHBLEND}")
        def field(shift, bits):
            a = s.id("sbf"); s.decl.append(f"{a} = OpSpecConstantOp {s.t(SU32)} ShiftRightLogical {sb} {self.u32(shift)}")
            b = s.id("sbf"); s.decl.append(f"{b} = OpSpecConstantOp {s.t(SU32)} BitwiseAnd {a} {self.u32((1 << bits) - 1)}"); return b
        on = s.id("sbon"); s.decl.append(f"{on} = OpSpecConstantOp {s.t(SB)} INotEqual {sb} {self.u32(0)}")
        f_src, f_dst = (field(1, 5), field(6, 5), field(11, 3)), (field(14, 5), field(19, 5), field(24, 3))
        mask = field(27, 4)
        self.interlock = True
        s.caps.add("FragmentShaderPixelInterlockEXT"); s.exts.add("SPV_EXT_fragment_shader_interlock")
        self.e("OpBeginInvocationInterlockEXT")
        body, done = self.new_block("sblend"), self.new_block("sbdone")
        self.cur.term = ("cond", on, body.name, done.name); self.cur = body
        fc = self.op(v4f, "OpLoad", self.builtin("FragCoord", v4f))
        xy = self.op(("vec", 2, SU32), "OpConvertFToU", self.op(("vec", 2, SF32), "OpVectorShuffle", fc, fc, "0", "1"))
        if not hasattr(self, "_blend_arr"):
            img_t = ("image", SF32, "2D", 2, 0)
            arr = s.var("UniformConstant", ("rtarray", img_t), "sbimgs")
            s.annot += [f"OpDecorate {arr} DescriptorSet 0", f"OpDecorate {arr} Binding 2", f"OpDecorate {arr} Coherent"]
            s.caps |= {"RuntimeDescriptorArray", "StorageImageReadWithoutFormat", "StorageImageWriteWithoutFormat"}
            self._blend_arr = (arr, img_t)
        arr, img_t = self._blend_arr
        idx = self.op(SU32, "OpUConvert", self.table_entry(SLOT_BLENDIMG))
        img = self.op(img_t, "OpLoad", self.op(("ptr", "UniformConstant", img_t), "OpAccessChain", arr, idx))
        dst = self.op(v4f, "OpImageRead", img, xy)
        k = self.psb_load(self.table_entry(SLOT_BLENDK), v4f, 16)
        cv = (lambda x: self.op(vP, "OpFConvert", x)) if P != SF32 else (lambda x: x)
        S, D, K = cv(src), cv(dst), cv(k)          # a half output arrives widened, exactly; narrowing it back is exact too
        one, zero = s.c(P, 1.0), s.c(P, 0.0)
        ch = lambda v, j: self.op(P, "OpCompositeExtract", v, str(j))
        def nc(r): s.annot.append(f"OpDecorate {r} NoContraction"); return r
        sub1 = lambda x: nc(self.op(P, "OpFSub", one, x))
        Sa, Da, Ka = ch(S, 3), ch(D, 3), ch(K, 3)
        out = []
        for j in range(4):
            fs, fd, fo = (f_src if j < 3 else f_dst)[0], (f_src if j < 3 else f_dst)[1], (f_src if j < 3 else f_dst)[2]
            Sc, Dc, Kc = ch(S, j), ch(D, j), ch(K, j)
            sat = self.ext(P, "FMin", [Sa, sub1(Da)]) if j < 3 else one
            vals = [zero, one, Sc, sub1(Sc), Sa, sub1(Sa), Dc, sub1(Dc), Da, sub1(Da), sat, Kc, sub1(Kc), Ka, sub1(Ka)]
            def factor(code):
                r = one                               # 15 and up are dual-source factors, which the translator does not produce
                for n in range(len(vals) - 1, -1, -1): r = self.op(P, "OpSelect", self.op(SB, "OpIEqual", code, self.u32(n)), vals[n], r)
                return r
            sf, df = factor(fs), factor(fd)
            a = nc(self.op(P, "OpFMul", Sc, sf)); b = nc(self.op(P, "OpFMul", Dc, df))
            neg = lambda x: self.op(P, "OpFNegate", x)
            if P == SF32:   # float: any order is exact enough to match (measured); this one keeps the products apart
                add, subt, rsub = self.fused(P, Dc, df, a), self.fused(P, neg(Dc), df, a), self.fused(P, Dc, df, neg(a))
            else:
                dfone = self.op(SB, "OpIEqual", fd, self.u32(1))
                pick = lambda x, y: self.op(P, "OpSelect", dfone, x, y)
                add = pick(self.fused(P, Sc, sf, b), self.fused(P, Dc, df, a))
                # Apple's compiler simplifies the equation first (measured): a constant factor and its complement give a mix, D + K * (S - D); a factor equal to
                # the other term's colour is taken out, D * (S + Y) or S * (X + D).
                eq = lambda code, *ns: self.any_of([self.op(SB, "OpIEqual", code, self.u32(n)) for n in ns])
                lerp = self.op(SB, "OpLogicalAnd", eq(fs, 11, 13) if j == 3 else eq(fs, 11), eq(fd, 12, 14) if j == 3 else eq(fd, 12))
                lerp = self.op(SB, "OpLogicalAnd", lerp, self.op(SB, "OpIEqual", self.op(SU32, "OpIAdd", fs, self.u32(1)), fd))
                diff = nc(self.op(P, "OpFSub", Sc, Dc))
                add = self.op(P, "OpSelect", lerp, self.fused(P, sf, diff, Dc), add)
                takeD = eq(fs, 6, 8) if j == 3 else eq(fs, 6)
                add = self.op(P, "OpSelect", takeD, nc(self.op(P, "OpFMul", Dc, nc(self.op(P, "OpFAdd", Sc, df))))
                              , add)
                takeS = eq(fd, 2, 4) if j == 3 else eq(fd, 2)
                add = self.op(P, "OpSelect", takeS, nc(self.op(P, "OpFMul", Sc, nc(self.op(P, "OpFAdd", sf, Dc)))), add)
                subt = pick(self.fused(P, Sc, sf, neg(b)), self.fused(P, neg(Dc), df, a))
                rsub = pick(self.fused(P, neg(Sc), sf, b), self.fused(P, Dc, df, neg(a)))
            mn, mx = self.ext(P, "FMin", [Sc, Dc]), self.ext(P, "FMax", [Sc, Dc])
            r = mx
            for n, x in ((3, mn), (2, rsub), (1, subt), (0, add)): r = self.op(P, "OpSelect", self.op(SB, "OpIEqual", fo, self.u32(n)), x, r)
            r = self.ext(P, "NClamp", [r, zero, one])
            if P != SF32: r = self.op(SF32, "OpFConvert", r)
            bit = self.op(SU32, "OpBitwiseAnd", mask, self.u32(1 << j))
            r = self.op(SF32, "OpSelect", self.op(SB, "OpINotEqual", bit, self.u32(0)), self.unorm8_exact(r), self.op(SF32, "OpCompositeExtract", dst, str(j)))
            out.append(r)
        self.e(f"OpImageWrite {img} {xy} {self.op(v4f, 'OpCompositeConstruct', *out)}")
        body.term = ("br", done.name); self.cur = done
        self.e("OpEndInvocationInterlockEXT")

    def any_of(self, conds):
        r = conds[0]
        for c in conds[1:]: r = self.op(SB, "OpLogicalOr", r, c)
        return r

    def unorm8_exact(self, x):
        """k / 255 for k = x * 255 rounded to nearest even, the product taken exactly: a float product can land on a half-way point the exact one is beside (Apple's
        conversion rounds the exact value; measured on the float blends of 4.INIX-617)."""
        s = self.s; c255 = s.c(SF32, 255.0)
        p = self.op(SF32, "OpFMul", x, c255); s.annot.append(f"OpDecorate {p} NoContraction")
        e = self.ext(SF32, "Fma", [x, c255, self.op(SF32, "OpFNegate", p)])      # x * 255 - p, exactly
        fl = self.ext(SF32, "Floor", [p])
        tie = self.op(SB, "OpFOrdEqual", self.op(SF32, "OpFSub", p, fl), s.c(SF32, 0.5))
        up = self.op(SF32, "OpFAdd", fl, s.c(SF32, 1.0))
        k = self.op(SF32, "OpSelect", tie, self.op(SF32, "OpSelect", self.op(SB, "OpFOrdGreaterThan", e, s.c(SF32, 0.0)), up,
                                                     self.op(SF32, "OpSelect", self.op(SB, "OpFOrdLessThan", e, s.c(SF32, 0.0)), fl, self.ext(SF32, "RoundEven", [p]))),
                    self.ext(SF32, "RoundEven", [p]))
        return self.op(SF32, "OpFDiv", k, c255)

    def snap_unorm8(self, ot, v, loc=0):
        """Apple's conversion is round(saturate(x) * 255) in float (measured: 100% of MetalPetal's premultiplyAlpha). A GPU's own is not (RADV exports 16 bits first and lands 1 low on
        about 2% of bytes), so the shader rounds and writes k / 255, which every conversion takes to k. Off for blended and non-unorm8 attachments: the runtime sets SPEC_UNORM8."""
        s = self.s
        if not hasattr(self, "_unorm8"): self._unorm8 = {}
        if loc not in self._unorm8:
            u = self._unorm8[loc] = s.id("unorm8"); s.decl.append(f"{u} = OpSpecConstantFalse {s.t(SB)}")
            s.annot.append(f"OpDecorate {u} SpecId {SPEC_UNORM8 if not loc else SPEC_UNORM8X + loc}")
        k = lambda x: s.composite(ot, [s.c(SF32, x)] * ot[1]) if ot[0] == "vec" else s.c(SF32, x)
        x = self.ext(ot, "NClamp", [v, k(0.0), k(1.0)])
        # 10.INIX-719: Apple rounds the exact product, not the float one (fx719: 0.9f gives 229 and 0.3f 77, where the float product is the tie 229.5 or 76.5). x * 255 is
        # x * 256 - x; Knuth's two-sum gives the float sum t and its exact error e, and a tie in t goes the way e points.
        nc = lambda r: (s.annot.append(f"OpDecorate {r} NoContraction"), r)[1]
        a = nc(self.op(ot, "OpFMul", x, k(256.0))); b = self.op(ot, "OpFNegate", x)
        t = nc(self.op(ot, "OpFAdd", a, b)); bb = nc(self.op(ot, "OpFSub", t, a))
        e = nc(self.op(ot, "OpFAdd", nc(self.op(ot, "OpFSub", a, nc(self.op(ot, "OpFSub", t, bb)))), nc(self.op(ot, "OpFSub", b, bb))))
        fl = self.ext(ot, "Floor", [t]); bt = ("vec", ot[1], SB) if ot[0] == "vec" else SB
        tie = self.op(bt, "OpFOrdEqual", nc(self.op(ot, "OpFSub", t, fl)), k(0.5))
        up = self.op(ot, "OpSelect", self.op(bt, "OpFOrdGreaterThan", e, k(0.0)), nc(self.op(ot, "OpFAdd", fl, k(1.0))), fl)
        r = self.op(ot, "OpSelect", self.op(bt, "OpLogicalAnd", tie, self.op(bt, "OpFOrdNotEqual", e, k(0.0))), up, self.ext(ot, "RoundEven", [t]))
        result = self.op(ot, "OpSelect", self._unorm8[loc], self.op(ot, "OpFDiv", r, k(255.0)), v)
        if ot == ("vec", 4, SF32):
            if not hasattr(self, "_a8_targets"):
                self._a8_targets = s.id("a8_targets")
                s.decl.append(f"{self._a8_targets} = OpSpecConstant {s.t(SU32)} 0")
                s.annot.append(f"OpDecorate {self._a8_targets} SpecId {SPEC_A8_TARGETS}")
            bit = self.op(SU32, "OpBitwiseAnd", self._a8_targets, self.u32(1 << loc))
            alpha = self.op(ot, "OpVectorShuffle", result, result, "3", "1", "2", "3")
            result = self.op(ot, "OpSelect", self.op(SB, "OpINotEqual", bit, self.u32(0)), alpha, result)
        return result

    def mesh_epilogue(self):
        """barrier; SetMeshOutputsEXT(maxv, count); each thread copies vertices and indices i = lid, lid + size, ... (two counted loops)."""
        s = self.s; me = self.mesh; v4 = ("vec", 4, SF32)
        self.e(f"OpControlBarrier {self.u32(2)} {self.u32(2)} {self.u32(0x108)}")
        cnt = self.op(SU32, "OpLoad", me["count"])
        self.e(f"OpSetMeshOutputsEXT {self.u32(me['maxv'])} {cnt}")
        posout_t = ("struct", (v4,), "meshpv")
        sid = s.t(posout_t); s.annot += [f"OpDecorate {sid} Block", f"OpMemberDecorate {sid} 0 BuiltIn Position"]
        posout = s.var("Output", ("array", me["maxv"], posout_t), "mvout")
        idxout = s.var("Output", ("array", me["maxp"], ("vec", 3, SU32)), "mprim"); s.annot.append(f"OpDecorate {idxout} BuiltIn PrimitiveTriangleIndicesEXT")
        lid = self.op(SU32, "OpLoad", self.builtin("LocalInvocationIndex", SU32))
        ids, _ = self.wg_size()
        size = self.op(SU32, "OpIMul", self.op(SU32, "OpIMul", ids[0], ids[1]), ids[2])
        def body_v(i):
            v = self.op(v4, "OpLoad", self.op(("ptr", "Workgroup", v4), "OpAccessChain", me["pos"], i))
            self.e(f"OpStore {self.op(('ptr', 'Output', v4), 'OpAccessChain', posout, i, self.u32(0))} {v}")
        def body_p(i):
            b3 = self.op(SU32, "OpIMul", i, self.u32(3))
            parts = [self.op(SU32, "OpLoad", self.op(("ptr", "Workgroup", SU32), "OpAccessChain", me["idx"], self.op(SU32, "OpIAdd", b3, self.u32(k)))) for k in range(3)]
            self.e(f"OpStore {self.op(('ptr', 'Output', ('vec', 3, SU32)), 'OpAccessChain', idxout, i)} {self.op(('vec', 3, SU32), 'OpCompositeConstruct', *parts)}")
        self.counted_loop(lid, size, self.u32(me["maxv"]), body_v)
        self.counted_loop(lid, size, cnt, body_p)
        self.cur.term = ("raw", "OpReturn")

    def counted_loop(self, start, step, limit, body):
        """for (i = start; i < limit; i += step) body(i), as blocks the structuriser turns into a loop."""
        iv = self.fvar(SU32, "li")
        self.e(f"OpStore {iv} {start}")
        h, b, x = self.new_block("lh"), self.new_block("lb"), self.new_block("lx")
        self.cur.term = ("br", h.name)
        self.cur = h; i = self.op(SU32, "OpLoad", iv); c = self.op(SB, "OpULessThan", i, limit); h.term = ("cond", c, b.name, x.name)
        self.cur = b; body(i); self.e(f"OpStore {iv} {self.op(SU32, 'OpIAdd', i, step)}"); self.cur.term = ("br", h.name)
        self.cur = x
        return h.name

    # ---- output -----------------------------------------------------------------------------------------------------------------------------------------------------------
    def finish(self, cfg):
        s = self.s
        if "MinLod" in s.caps and not RESOURCE_MIN_LOD:
            raise Unsupported("sample with MinLod requires Vulkan shaderResourceMinLod")
        model = MODEL[self.stage] if not self.patch else "TessellationEvaluation"
        main = s.id("main")
        if self.stage in ("kernel", "mesh", "object"):
            ids, comp = self.wg_size()
            # Delay the defaults until lowering has identified all derivative operations.
            dims = (2, 2, 1) if self.compute_derivatives else (1, 1, 1)
            u32 = s.t(SU32)
            vec3 = s.t(("vec", 3, SU32))
            decl = [f"{i} = OpSpecConstant {u32} {d}" for i, d in zip(ids, dims)]
            decl.append(f"{comp} = OpSpecConstantComposite {vec3} {' '.join(ids)}")
            s.decl[self.wg_decl:self.wg_decl] = decl
            s.annot.extend(f"OpDecorate {i} SpecId {SPEC_WG + j}" for j, i in enumerate(ids))
            s.modes.append(f"OpExecutionModeId {main} LocalSizeId {' '.join(ids)}")
        if self.compute_derivatives:
            ext = "NV" if COMPUTE_DERIVATIVES_EXT == "NV" else "KHR"
            s.exts.add(f"SPV_{ext}_compute_shader_derivatives")
            s.caps.add(f"ComputeDerivativeGroupQuads{ext}")
            s.modes.append(f"OpExecutionMode {main} DerivativeGroupQuads{ext}")
            self.refl.append("compute_derivatives")
        if self.stage == "fragment":
            s.modes.append(f"OpExecutionMode {main} OriginUpperLeft")
            if getattr(self, "depth", False): s.modes.append(f"OpExecutionMode {main} DepthReplacing")
            if "stencil" in self.refl: s.modes.append(f"OpExecutionMode {main} StencilRefReplacingEXT")   # Vulkan wants it with FragStencilRefEXT
            if getattr(self, "interlock", False): s.modes.append(f"OpExecutionMode {main} PixelInterlockOrderedEXT")
        if self.patch:
            # Metal's defaults (pow2 partitioning, which Vulkan does not have, and clockwise winding); the pipeline's own settings are not seen here.
            s.caps.add("Tessellation")
            s.modes += [f"OpExecutionMode {main} {'Triangles' if self.patch[0] == 'triangle' else 'Quads'}", f"OpExecutionMode {main} SpacingEqual",
                        f"OpExecutionMode {main} VertexOrderCw"]
            self.refl.append(f"patch {self.patch[0]} {self.patch[1]}")
        # Metal keeps half denormals. RADV uses the same mode for half and double.
        if "Float16" in s.caps and DENORM_PRESERVE_16:
            s.caps.add("DenormPreserve"); s.modes.append(f"OpExecutionMode {main} DenormPreserve 16")
            if "Float64" in s.caps and DENORM_PRESERVE_64:
                s.modes.append(f"OpExecutionMode {main} DenormPreserve 64")
        if self.stage == "mesh":
            s.modes += [f"OpExecutionMode {main} OutputVertices {self.mesh['maxv']}", f"OpExecutionMode {main} OutputPrimitivesEXT {self.mesh['maxp']}", f"OpExecutionMode {main} OutputTrianglesEXT"]
        s.func_text = self.function_text(main, cfg) + getattr(s, "func_text_ctor", [])
        s.names.append(f'OpName {main} "{self.fname}"')
        gen_srcs = self.gen_srcs | self.ctor_gen_srcs | self.gen_comparison_srcs
        if gen_srcs or "gen" in self.kind.values():
            self.refl.append("gentag %d" % sum(1 << (GEN_TAG[k] >> 62) for k in gen_srcs))
        if self.stage == "kernel":
            self.refl.append(f"barrier {int(bool(self.tile_collective_width) or self.has_barrier())}")
        if self.tg_static: self.refl.append(f"tgstatic {self.tg_static}")
        if self.matrix_scratch_bytes_per_simdgroup:
            self.refl.append(f"matrix_scratch_bytes_per_simdgroup {self.matrix_scratch_bytes_per_simdgroup}")
        if self.imageblock:
            pixel_bytes = size_align(self.imageblock)[0] + (4 if self.discarded else 0)
            self.refl.append(f"imageblock_bytes {pixel_bytes} {int(hasattr(self, '_tg'))}")
        if self.implicit_tile_access:
            full_simdgroup = any(cap.startswith("GroupNonUniform") and cap not in ("GroupNonUniform", "GroupNonUniformQuad")
                                 for cap in s.caps)
            if self.implicit_tile_subgroup32 or full_simdgroup:
                self.refl.append("implicit_tile_subgroup32")
        if self.payload_bytes: self.refl.append(f"payload {self.payload_bytes}")
        return s.text(model, main), self.refl, self.varyings

    def function_text(self, fid, cfg):
        ft = self.s.t(("fn", ("void",), ()))
        lines = [f"{fid} = OpFunction {self.s.t(('void',))} None {ft}"]
        order, merges = cfg
        for bn in order:
            b = self.blocks[bn]
            lines.append(f"%{bn} = OpLabel")
            if bn == order[0]: lines += self.fvars
            lines += b.code
            mg = merges.get(bn)
            if mg and mg[0] == "loop": lines.append(f"OpLoopMerge %{mg[1]} %{mg[2]} None")
            elif mg and mg[0] == "sel": lines.append(f"OpSelectionMerge %{mg[1]} None")
            t = b.term
            if t[0] == "br": lines.append(f"OpBranch %{t[1]}")
            elif t[0] == "cond": lines.append(f"OpBranchConditional {t[1]} %{t[2]} %{t[3]}")
            elif t[0] == "unreachable": lines.append("OpUnreachable")
            elif t[0] == "raw": lines.append(t[1])
        lines.append("OpFunctionEnd")
        return lines


def llvm_rpo(f):
    """The function's blocks in reverse postorder, so every value is translated after its definition."""
    blocks = dict(f.blocks); seen, out = set(), []
    def visit(n):
        seen.add(n)
        t = blocks[n][-1] if blocks[n] else None
        succ = list(t.extra.get("targets", [])) if t is not None else []
        if t is not None and t.op == "switch": succ = [t.extra["default"]] + [b for _, b in t.extra["cases"]]   # 10.INIX-715: a switch's successors too
        for s in succ:
            if s not in seen: visit(s)
        out.append(n)
    visit(f.blocks[0][0])
    return [(n, blocks[n]) for n in reversed(out)]


def fold_aggregate_extracts(f):
    """Keep symbolic pointers visible to pointer analysis and texture calls."""
    def literal(operand):
        return operand[0] == "const" and operand[2] in ("struct", "array")

    fields = {}

    def resolve(operand):
        return fields.get(operand[1], operand) if operand[0] == "local" else operand

    for _, insts in llvm_rpo(f):
        for i in insts:
            if i.op != "extractvalue": continue
            field = resolve(i.args[0])
            for index in i.extra["idx"]:
                if not literal(field): break
                field = field[3][index]
            else:
                if field[0] in ("global", "gep") or literal(field): fields[i.res] = field
    if not fields: return f

    # Resolve uses after discovering all fields. A loop phi can refer to a later block.
    def rewrite(i):
        args = [resolve(operand) for operand in i.args]
        return i if args == i.args else llparse.Inst(i.res, i.op, i.ty, args, i.extra)

    result = copy(f)
    result.blocks = [(name, [rewrite(i) for i in insts if i.res not in fields])
                     for name, insts in f.blocks]
    return result


def member_list(t):
    if t[0] == "struct": return [(field_offset(t, j), e) for j, e in enumerate(t[1])]
    es, _ = size_align(t[2]); return [(j * es, t[2]) for j in range(t[1])]


def indexed_type(t, indices):
    for j in indices:
        t = t[1][j] if t[0] == "struct" else t[2]
    return t


def pointer_paths(t):
    if t[0] == "ptr": return {()}
    if t[0] == "struct":
        return {(j,) + path for j, et in enumerate(t[1]) for path in pointer_paths(et)}
    if t[0] == "array":
        inner = pointer_paths(t[2])
        if inner: return {(j,) + path for j in range(t[1]) for path in inner}
    return set()


def c_string(v):
    """LLVM's c"..." text: printable bytes and \\XX escapes."""
    t = v[1:].strip('"'); out = bytearray(); j = 0
    while j < len(t):
        if t[j] == "\\" and t[j + 1] == "\\": out.append(92); j += 2
        elif t[j] == "\\": out.append(int(t[j + 1:j + 3], 16)); j += 3
        else: out.append(ord(t[j])); j += 1
    return bytes(out)


def const_scalars(c, t, base=0):
    kind = c[2]
    if kind in ("int", "fp", "bool"): return [(base, t, c[3])]
    if kind in ("zero", "undef", "poison", "null"): return []
    if kind == "splat": es, _ = size_align(t[2]); return [x for j in range(t[1]) for x in const_scalars(c[3], t[2], base + j * es)]
    if kind in ("vec", "array"):
        es, _ = size_align(t[2]); return [x for j, e in enumerate(c[3]) for x in const_scalars(e, t[2], base + j * es)]
    if kind == "struct": return [x for j, e in enumerate(c[3]) for x in const_scalars(e, t[1][j], base + field_offset(t, j))]
    if kind == "bytes": return [(base + j, ("int", 8), b) for j, b in enumerate(c_string(c[3]))]
    raise Unsupported(f"global initialiser {kind}")


def write_const_bytes(words, off, t, v):
    if t[0] == "int": n = size_align(t)[0]; data = (int(v) & ((1 << (8 * n)) - 1)).to_bytes(n, "little")
    elif t[0] == "float": data = struct.pack("<f", v)
    elif t[0] == "half": data = struct.pack("<e", v)
    elif t[0] == "bfloat": data = struct.pack("<f", v)[2:]
    elif t[0] == "double": data = struct.pack("<d", v)
    else: raise Unsupported(f"initialiser of {t}")
    for k, byte in enumerate(data):
        w, sh = (off + k) // 4, 8 * ((off + k) % 4)
        words[w] = (words[w] & ~(0xFF << sh)) | (byte << sh)


NARROW_SUNK = {"fadd", "fsub"}
BF_ROUNDED = {"fadd", "fsub", "fmul", "fdiv", "frem", "fptrunc", "uitofp", "sitofp", "call", "bitcast"}
BIN = {"add": "OpIAdd", "sub": "OpISub", "mul": "OpIMul", "udiv": "OpUDiv", "sdiv": "OpSDiv", "urem": "OpUMod", "srem": "OpSRem", "shl": "OpShiftLeftLogical",
       "lshr": "OpShiftRightLogical", "ashr": "OpShiftRightArithmetic", "and": "OpBitwiseAnd", "or": "OpBitwiseOr", "xor": "OpBitwiseXor",
       "fadd": "OpFAdd", "fsub": "OpFSub", "fmul": "OpFMul", "fdiv": "OpFDiv", "frem": "OpFRem"}
ICMP = {"eq": "OpIEqual", "ne": "OpINotEqual", "ugt": "OpUGreaterThan", "uge": "OpUGreaterThanEqual", "ult": "OpULessThan", "ule": "OpULessThanEqual",
        "sgt": "OpSGreaterThan", "sge": "OpSGreaterThanEqual", "slt": "OpSLessThan", "sle": "OpSLessThanEqual"}
FCMP = {"oeq": "OpFOrdEqual", "one": "OpFOrdNotEqual", "ogt": "OpFOrdGreaterThan", "oge": "OpFOrdGreaterThanEqual", "olt": "OpFOrdLessThan", "ole": "OpFOrdLessThanEqual",
        "ueq": "OpFUnordEqual", "une": "OpFUnordNotEqual", "ugt": "OpFUnordGreaterThan", "uge": "OpFUnordGreaterThanEqual", "ult": "OpFUnordLessThan", "ule": "OpFUnordLessThanEqual"}
CASTS_ = {"zext", "sext", "trunc", "fptrunc", "fpext", "uitofp", "sitofp", "fptoui", "fptosi", "bitcast", "ptrtoint", "inttoptr", "addrspacecast"}
TEX_CALL = re.compile(r"air\.(sample|gather|read|write|get_width|get_height|get_depth|get_array_size|get_num_mip_levels)_texture_(1d|1d_array|2d|2d_array|3d|cube|cube_array)(_grad)?(?:\..*)?")
LOD_CALL = re.compile(r"air\.calculate_(clamped|unclamped)_lod_texture_(1d|1d_array|2d|2d_array|3d|cube|cube_array)(?:\..*)?")   # mo-4zvmmv
TEX_SHAPE = {"1d": ("1D", 0), "1d_array": ("1D", 1), "2d": ("2D", 0), "2d_array": ("2D", 1), "3d": ("3D", 0), "cube": ("Cube", 0), "cube_array": ("Cube", 1)}
DIM_N = {"1D": 1, "2D": 2, "3D": 3, "Cube": 3}   # coordinates a sample takes (a cube: a direction)
GLSL_F = {"fabs": "FAbs", "sqrt": "Sqrt", "rsqrt": "InverseSqrt", "sin": "Sin", "cos": "Cos", "tan": "Tan", "exp": "Exp", "exp2": "Exp2", "log": "Log", "log2": "Log2",
          "pow": "Pow", "powr": "Pow", "fmin": "FMin", "fmax": "FMax", "minnum": "FMin", "maxnum": "FMax", "floor": "Floor", "ceil": "Ceil", "trunc": "Trunc", "rint": "RoundEven",
          "round": "Round", "fract": "Fract", "fma": "Fma", "fmuladd": "Fma", "mix": "FMix", "clamp": "FClamp", "step": "Step", "smoothstep": "SmoothStep", "sign": "FSign",
          "asin": "Asin", "acos": "Acos", "atan": "Atan", "atan2": "Atan2", "sinh": "Sinh", "cosh": "Cosh", "tanh": "Tanh", "length": "Length", "normalize": "Normalize",
          "distance": "Distance", "cross": "Cross", "reflect": "Reflect"}
APPLE_FN = {"exp", "exp2", "log", "log2", "sqrt", "rsqrt", "pow", "powr", "fmod"}   # air.fast_* functions lowered to Apple's results (4.INIX-646: apple_*)
HALF_VIA_FLOAT = {"sin", "cos", "tan", "exp", "exp2", "log", "log2", "pow", "powr", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh"}
GLSL_I = {"abs": "SAbs", "min": ("SMin", "UMin"), "max": ("SMax", "UMax"), "umin": "UMin", "umax": "UMax", "smin": "SMin", "smax": "SMax",
          "clamp": ("SClamp", "UClamp")}
BUILTIN_IN = {
    "air.thread_position_in_grid": ("GlobalInvocationId", 3, False), "air.thread_position_in_threadgroup": ("LocalInvocationId", 3, False),
    "air.thread_index_in_threadgroup": ("LocalInvocationIndex", 1, False), "air.threadgroup_position_in_grid": ("WorkgroupId", 3, False),
    "air.threadgroups_per_grid": ("NumWorkgroups", 3, False), "air.thread_index_in_simdgroup": ("SubgroupLocalInvocationId", 1, False),
    "air.threads_per_simdgroup": ("SubgroupSize", 1, False), "air.simdgroup_index_in_threadgroup": ("SubgroupId", 1, False),
    "air.simdgroups_per_threadgroup": ("NumSubgroups", 1, False),
    # 10.INIX-715: the lane in its 2x2 quad: subgroups are made of whole quads, in order, so the subgroup lane's low two bits
    "air.thread_index_in_quadgroup": ("SubgroupLocalInvocationId", 1, False),
    "air.vertex_id": ("VertexIndex", 1, False), "air.instance_id": ("InstanceIndex", 1, False), "air.base_vertex": ("BaseVertex", 1, False), "air.base_instance": ("BaseInstance", 1, False),
    "air.position": ("FragCoord", 4, False), "air.front_facing": ("FrontFacing", 1, True), "air.point_coord": ("PointCoord", 2, False),
    "air.position_in_patch": ("TessCoord", 3, False), "air.patch_id": ("PrimitiveId", 1, False),
    # 10.INIX-714: layered and vertex-amplified rendering. amplification_id is the view of a multiview pass (0 outside one: an amplification count of 1)
    "air.primitive_id": ("PrimitiveId", 1, True), "air.sample_id": ("SampleId", 1, True),
    "air.viewport_array_index": ("ViewportIndex", 1, True), "air.render_target_array_index": ("Layer", 1, True), "air.amplification_id": ("ViewIndex", 1, True),
}
BUILTIN_CAP = {"ViewportIndex": "MultiViewport", "Layer": "Geometry", "ViewIndex": "MultiView", "SampleId": "SampleRateShading"}


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# structuriser
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def succs(b):
    t = b.term
    if t is None: raise Unsupported(f"block {b.name} has no terminator")
    if t[0] == "br": return [t[1]]
    if t[0] == "cond": return [t[2], t[3]]
    return []


def rpo(blocks, entry, extra=None):
    def successors(n):
        return succs(blocks[n]) + (extra.get(n, []) if extra else [])
    return reverse_postorder(entry, successors)


def reverse_postorder(entry, successors):
    seen, out = set(), []
    stack = [(entry, iter(successors(entry)))]
    seen.add(entry)
    while stack:
        n, it = stack[-1]
        for s in it:
            if s not in seen:
                seen.add(s); stack.append((s, iter(successors(s)))); break
        else:
            stack.pop(); out.append(n)
    return out[::-1]


def dominators(blocks, entry):
    order = rpo(blocks, entry)
    preds = {n: [] for n in order}
    for n in order:
        for s in succs(blocks[n]):
            if s in preds: preds[s].append(n)
    return order, immediate_dominators(order, preds), preds


def immediate_dominators(order, preds):
    entry = order[0]
    idx = {n: i for i, n in enumerate(order)}
    idom = {entry: entry}
    changed = True
    while changed:
        changed = False
        for n in order[1:]:
            ps = [p for p in preds[n] if p in idom]
            new = ps[0]
            for p in ps[1:]:
                a, b = p, new
                while a != b:
                    while idx[a] > idx[b]: a = idom[a]
                    while idx[b] > idx[a]: b = idom[b]
                new = a
            if idom.get(n) != new: idom[n] = new; changed = True
    return idom


def dominates(idom, a, b):
    while True:
        if a == b: return True
        if idom[b] == b: return False
        b = idom[b]


def watchdog(tx, lh, h, newb):
    """INIX_AIR_LOOP_LIMIT: between the loop header lh and the old header h, count one iteration against the limit for the whole invocation; past it, flag the stop and return.
    A return is the only exit that needs no value from the loop body, so nothing downstream reads a definition the stop skipped. Returns the new blocks."""
    B = tx.blocks
    if getattr(tx, "wd_count", None) is None:
        tx.wd_count = tx.s.id("wd")
        tx.fvars.append(f"{tx.wd_count} = OpVariable {tx.s.t(('ptr', 'Function', SU32))} Function {tx.s.null(SU32)}")
    chk, stop = newb("WD", ("br", h)), newb("WX", ("raw", "OpReturn"))
    B[lh].term = ("br", chk)
    tx.cur = B[chk]
    n = tx.op(SU32, "OpIAdd", tx.op(SU32, "OpLoad", tx.wd_count), tx.u32(1))
    tx.e(f"OpStore {tx.wd_count} {n}")
    B[chk].term = ("cond", tx.op(SB, "OpULessThan", n, tx.u32(tx.loop_limit)), h, stop)
    tx.cur = B[stop]
    tx.report_escape()
    tx.psb_store(tx.flags, SU32, tx.u32(1), 4)
    return {chk, stop}


def structurize(tx, entry):
    B = tx.blocks
    def newb(hint, term):
        b = tx.new_block(hint); b.term = term; return b.name
    def retarget(n, old, new):
        t = B[n].term
        if t[0] == "br" and t[1] == old: B[n].term = ("br", new)
        elif t[0] == "cond": B[n].term = ("cond", t[1], new if t[2] == old else t[2], new if t[3] == old else t[3])
    order, idom, preds = dominators(B, entry)
    # loops
    headers = {}
    for n in order:
        for s in succs(B[n]):
            if s in idom and dominates(idom, s, n): headers.setdefault(s, []).append(n)
    # reducibility: every retreating edge must be a back edge
    pos = {n: i for i, n in enumerate(order)}
    for n in order:
        for s in succs(B[n]):
            if s in pos and pos[s] <= pos[n] and not dominates(idom, s, n): raise Unsupported("irreducible control flow")
    loops = []
    for h, latches in headers.items():
        body = {h}; work = [l for l in latches if l != h]; body |= set(work)
        while work:
            x = work.pop()
            for p in preds[x]:
                if p not in body: body.add(p); work.append(p)
        loops.append([h, body])
    loops.sort(key=lambda l: len(l[1]))
    info = []
    watched, watched_merge = set(), {}     # blocks of the loop watchdog (INIX_AIR_LOOP_LIMIT), which are not ordinary selections, and each check's merge block
    for h, body in loops:
        exits = {(u, v) for u in body for v in succs(B[u]) if v not in body}
        targets = {v for _, v in exits}
        many = sorted(targets) if len(targets) > 1 else None
        lh = newb("LH", ("br", h)); ct = newb("CT", ("br", lh))
        lm = newb("LM", ("unreachable",) if many or not targets else ("br", targets.pop()))
        for p in list(preds[h]) if h in preds else []:
            retarget(p, h, ct if p in body else lh)
        if h == entry: raise Unsupported("loop header at function entry")
        added = []
        if many:
            # A loop leaves to one merge block only. Each exit edge records its target in a variable and the merge block dispatches on it (`return` or `break 2` inside a loop).
            flag = tx.fvar(SU32, "exitk"); cur = lm
            for k, t in enumerate(many[:-1]):
                v, c = tx.s.id(), tx.s.id()
                B[cur].code += [f"{v} = OpLoad {tx.s.t(SU32)} {flag}", f"{c} = OpIEqual {tx.s.t(SB)} {v} {tx.u32(k)}"]
                nxt = many[-1] if k == len(many) - 2 else newb("LD", ("unreachable",))
                B[cur].term = ("cond", c, t, nxt)
                if nxt != many[-1]: added.append(nxt); cur = nxt
            for u, v in sorted(exits):
                store = f"OpStore {flag} {tx.u32(many.index(v))}"
                if B[u].term[0] == "br": B[u].code.append(store); retarget(u, v, lm)
                else:
                    e = newb("LE", ("br", lm)); B[e].code.append(store); added.append(e); retarget(u, v, e)
        else:
            for u, v in exits: retarget(u, v, lm)
        for other in loops:
            if other[1] is body: continue
            if h in other[1]: other[1] |= {lh, ct}
            if many and h in other[1]: other[1] |= {lm, *added}
            if B[lm].term[0] == "br" and B[lm].term[1] in other[1] and h in other[1]: other[1].add(lm)
        guard = watchdog(tx, lh, h, newb) if (tx.loop_limit and tx.stage in SAFE_STAGES
                    and not getattr(tx, "in_ctor", False) and h != getattr(tx, "imageblock_init", None)) else set()
        if guard:
            watched.update(guard); watched_merge[next(x for x in guard if B[x].term[0] == "cond")] = h
            for other in loops:
                if other[1] is not body and h in other[1]: other[1] |= guard
        body |= {lh, ct} | guard
        info.append((lh, lm, ct, body))
        order, idom, preds = dominators(B, entry)
    merges = {lh: ("loop", lm, ct) for lh, lm, ct, _ in info}
    merges.update({n: ("sel", h) for n, h in watched_merge.items()})
    loop_of_header = {lh: (lm, ct, body) for lh, lm, ct, body in info}
    loop_contexts = {}
    def context(n):
        if n not in loop_contexts:
            loop_contexts[n] = min((loop for loop in info if n in loop[3] and n != loop[0]),
                                   key=lambda loop: len(loop[3]), default=None)
        return loop_contexts[n]
    def post_dominator(n, shared=None, *, include_unreachable=True):
        """The nearest block every path from n passes through inside n's loop. When there is none, paths that end the function are left out (a return is legal in any
        construct), and then also the ones that break or continue the loop (legal from any selection in it). "X" when nothing is left in common."""
        ctx = context(n)
        # merges of the selections n is inside end the search: n's construct cannot reach past them
        ancestors = set()
        h = n
        while idom[h] != h:
            h = idom[h]
            ancestors.add(h)
        outer = {merges[h][1] for h in ancestors if h in merges and merges[h][0] == "sel"} - ancestors - {n}
        def rs(x, breaks):
            if x in outer: return ["X"]
            if x in loop_of_header and x != (ctx[0] if ctx else None):
                return [loop_of_header[x][0]]
            out = []
            for y in succs(B[x]):
                if y in outer: out.append(y)
                elif ctx and (y in (ctx[1], ctx[2]) or y not in ctx[3]):   # break or continue
                    if breaks: out.append("X")
                else: out.append(y)
            return out
        def nearest(breaks, returns, *, include_unreachable=True):
            # Selections outside loops can share this graph until an edge changes.
            use_shared = shared is not None and not ctx and not outer
            key = (breaks, returns, include_unreachable)
            if use_shared and key in shared: return shared[key].get(n, "X")
            work = list(order) if use_shared else [n]
            nodes = set(work)
            while work:
                x = work.pop()
                for y in rs(x, breaks):
                    if y != "X" and y not in nodes: nodes.add(y); work.append(y)
            live = {}
            for x in nodes:
                targets = rs(x, breaks)
                if not targets and returns and not succs(B[x]) and (include_unreachable or B[x].term[0] != "unreachable"):
                    targets = ["X"]
                live[x] = targets
            for x in outer & nodes: live[x] = ["X"]
            changed = True
            while changed:            # blocks whose every path ends the function (or breaks, when breaks are left out) are on no path that counts
                changed = False
                for x in list(live):
                    k = [y for y in live[x] if y == "X" or y in live]
                    if k != live[x]: live[x] = k; changed = True
                    if not k: del live[x]; changed = True
            # A post-dominator is a dominator in the graph with its edges reversed.
            incoming = {x: [] for x in (*live, "X")}
            for x, targets in live.items():
                for y in targets: incoming[y].append(x)
            pd = immediate_dominators(reverse_postorder("X", incoming.__getitem__), live)
            if use_shared: shared[key] = pd
            return pd.get(n, "X")
        if not include_unreachable:
            # A shared switch case can rejoin before a return even if the default is unreachable.
            # Keep real exits in the search so the join cannot move past them.
            return nearest(True, True, include_unreachable=False)
        for breaks, returns in ((True, True), (True, False), (False, False)):
            if not breaks and not ctx: break
            ip = nearest(breaks, returns)
            if ip != "X": return ip
        return "X"
    # joins that do not nest: a block Y entered from several depths of a selection (`if (a || b || c) Y`) cannot be the merge of the selections around it, and the ones it
    # is not the merge of would leave without a structured exit. The edges into Y and the edges to the header's merge go to one new block, a flag says which: Y runs from there.
    order, idom, preds = dominators(B, entry)
    specials = {x for lh, lm, ct, _ in info for x in (lh, lm, ct)} | watched
    for _ in range(512):
        hit = None
        post_dominators, shared = {}, {}
        for y in reversed(order):     # latest first: a join's flag block must come after every block that reaches it
            if y in specials or len(preds[y]) < 2: continue
            d = idom[y]
            if B[d].term[0] != "cond" or d in specials: continue
            ctx = context(d)
            if ctx and y not in ctx[3]: continue
            if d not in post_dominators:
                ip = post_dominator(d, shared)
                fallback = ip == "X"
                if fallback: ip = post_dominator(d, shared, include_unreachable=False)
                post_dominators[d] = ip, fallback
            ip, fallback = post_dominators[d]
            if ip == y or ip == "X": continue
            incoming = [u for u in preds.get(ip, ()) if dominates(idom, d, u) and not dominates(idom, y, u)]
            if fallback:
                # A path from either join target to a redirected predecessor would close a cycle.
                sources = set(preds[y]) | set(incoming)
                if any(not sources.isdisjoint(rpo(B, target)) for target in (y, ip)): continue
            hit = (d, y, ip, incoming); break
        if hit is None: break
        d, y, ip, incoming = hit
        flag = tx.fvar(SU32, "join"); join = newb("J", ("unreachable",))
        one, zero = tx.u32(1), tx.u32(0); added = [join]
        B[d].code.append(f"OpStore {flag} {zero}")
        for p in list(preds[y]):
            if B[p].term[0] == "cond":
                e = newb("JE", ("br", join)); added.append(e); B[e].code.append(f"OpStore {flag} {one}"); retarget(p, y, e)
            else:
                B[p].code.append(f"OpStore {flag} {one}"); retarget(p, y, join)
        for u in incoming: retarget(u, ip, join)
        v, c = tx.s.id(), tx.s.id()
        B[join].code += [f"{v} = OpLoad {tx.s.t(SU32)} {flag}", f"{c} = OpIEqual {tx.s.t(SB)} {v} {one}"]
        B[join].term = ("cond", c, y, ip)
        for _, _, _, body in info:
            if d in body: body.update(added)
        loop_contexts.clear()
        order, idom, preds = dominators(B, entry)
    else: raise Unsupported("joins do not converge")
    # selections
    order, idom, preds = dominators(B, entry)
    for n in list(order):
        t = B[n].term
        if t[0] != "cond" or n in watched: continue
        ip = post_dominator(n)
        if ip == "X":   # every path leaves; a join below n that is not nested (a switch with two values for one case) is the merge, so the selections inside can reach it
            ctx = context(n)
            joins = [y for y in idom if y != n and idom[y] == n and len(preds[y]) >= 2 and (not ctx or y in ctx[3]) and y not in loop_of_header]
            # Prefer a shared exit before ignoring unreachable paths in the merge search.
            if len(joins) == 1: ip = joins[0]
            else: ip = post_dominator(n, include_unreachable=False)
        if ip == "X":
            m = newb("U", ("unreachable",))
        else:
            m = newb("SM", ("br", ip))
            incoming = [u for u in preds.get(ip, ()) if dominates(idom, n, u)]
            for u in incoming: retarget(u, ip, m)
            if incoming:
                outside = [u for u in preds[ip] if u not in incoming]
                # The split preserves dominance between the old blocks.
                parent = incoming[0]
                for u in incoming[1:]:
                    while not dominates(idom, parent, u): parent = idom[parent]
                idom[m] = parent
                # Edges from blocks dominated by ip cannot provide a path around m.
                if all(dominates(idom, ip, u) for u in outside): idom[ip] = m
                preds[m], preds[ip] = incoming, [*outside, m]
        merges[n] = ("sel", m)
        for _, _, _, body in info:
            if n in body and (ip == "X" or ip in body): body.add(m)
        loop_contexts.clear()
    extra = {}
    for h, mg in merges.items(): extra.setdefault(h, []).extend(mg[1:])
    final = rpo(B, entry, extra)
    return final, merges


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def disasm(bc):
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "f.bc")
        with open(p, "wb") as fh: fh.write(bc)
        r = subprocess.run([os.environ.get("INIX_LLVM_DIS", "llvm-dis"), p, "-o", "-"], capture_output=True)
        if r.returncode: raise Unsupported("llvm-dis: " + r.stderr.decode()[:300])
        return r.stdout.decode()


def spv_ids(text):
    """10.INIX-717: spirv-as takes only letters, digits and _ in an ID; LLVM names of blocks and values may also have '.', '-' and '$' (MPS's inlined
    `..._j.exit` blocks). Those IDs are renamed outside strings; any other text is unchanged."""
    if not re.search(r"%[\w]*[.$-]", text): return text
    fix = lambda mm: "%" + mm.group(1).replace("_", "_u").replace(".", "_d").replace("-", "_m").replace("$", "_s") + "_X" if re.search(r"[.$-]", mm.group(1)) else mm.group(0)
    return "\n".join("\"".join(re.sub(r"%([\w.$-]+)", fix, part) if k % 2 == 0 else part for k, part in enumerate(line.split("\""))) for line in text.split("\n"))


def assemble(text, out):
    text = spv_ids(text)
    with tempfile.TemporaryDirectory() as t:
        src = os.path.join(t, "f.spvasm")
        with open(src, "w") as fh: fh.write(text)
        r = subprocess.run(["spirv-as", "--target-env", "vulkan1.3", src, "-o", out], capture_output=True)
        if r.returncode: raise Unsupported("spirv-as: " + r.stderr.decode()[:2000])
        r = subprocess.run(["spirv-val", "--target-env", "vulkan1.3", out], capture_output=True)
        if r.returncode: raise Unsupported("spirv-val: " + (r.stderr.decode() + r.stdout.decode())[:2000])


def named_locations(spv):
    """{OpName: word offset of the Location literal} of the variables of a module."""
    words = struct.unpack(f"<{len(spv) // 4}I", spv)
    names, locs = {}, {}
    i = 5
    while i < len(words):
        wc, opc = words[i] >> 16, words[i] & 0xFFFF
        if opc == 5:  # OpName
            raw = struct.pack(f"<{wc - 2}I", *words[i + 2:i + wc]); names[raw.split(b"\0")[0].decode()] = words[i + 1]
        if opc == 71 and words[i + 2] == 30: locs[words[i + 1]] = i + 3   # OpDecorate id Location n
        i += wc
    return {name: locs[vid] for name, vid in names.items() if vid in locs}


def location_words(spv, varyings):
    """Word offsets of the Location literal of each varying, so the runtime can match vertex outputs and fragment inputs by name."""
    locs, out = named_locations(spv), []
    for d, name, _ in varyings:
        if f"inix.{d}.{name}" not in locs: raise Unsupported(f"varying {name} lost in assembly")
        out.append(f"varying {d} {locs[f'inix.{d}.{name}']} {name}")
    return out


def option_words(spv, options):
    """`rtoption WORD ATTACHMENT CONSTANT BIT` for each output of output_options."""
    locs = named_locations(spv) if options else {}
    return [f"rtoption {locs[name]} {loc} {index} {bit}" for name, loc, index, bit in options]


def inline_calls(m, root, *, prefix="inl"):
    """Inline every call from ROOT to a function defined in the module (recursively, no recursion allowed). Values and blocks of each copy get a fresh prefix; the
    call's block is split, the copy's returns branch to the continuation, whose phi takes the return values."""
    f = m.funcs[root]; n = 0; undefined = []; clashed = False
    ancestry = {name: (root,) for name, _ in f.blocks}
    while True:
        site = next(((bi, k) for bi, (_, insts) in enumerate(f.blocks) for k, i in enumerate(insts)
                     if i.op == "call" and i.extra["callee"] in m.funcs and i.extra["callee"] != root and not m.funcs[i.extra["callee"]].section), None)
        if site is None:
            if clashed: drop_undefined(f, undefined)
            return
        bi, k = site; bname, insts = f.blocks[bi]; call = insts[k]
        g = m.funcs[call.extra["callee"]]
        parents = ancestry[bname]
        if g.name in parents:
            raise Unsupported(f"recursive function {g.name}")
        if clashing_call(call, g):
            insts[k] = clash_result(call)
            if call.res is not None: undefined.append(call.res)
            clashed = True
            continue
        n += 1; pre = f"{prefix}0x{n}_"
        sub = {pn: a for (_, pn), a in zip(g.params, call.args)}
        def op(o):
            if o[0] == "local": return sub.get(o[1], ("local", pre + o[1]))
            return o
        cont = f"{bname}{pre}cont"
        ancestry[cont] = parents
        copies, rets = [], []
        for gb, gi in g.blocks:
            body = []
            for i in gi:
                x = llparse.Inst(pre + i.res if i.res else None, i.op, i.ty, [op(a) for a in i.args], dict(i.extra))
                if "blocks" in x.extra: x.extra["blocks"] = [pre + b for b in x.extra["blocks"]]
                if "targets" in x.extra: x.extra["targets"] = [pre + t for t in x.extra["targets"]]
                if x.op == "icall" and x.args[0][0] == "global":
                    # A caller can pass a linked function symbol as a helper argument.
                    callee = x.args.pop(0)[1]
                    x.op = "call"
                    x.extra["callee"] = callee
                    if callee in parents or callee == g.name:
                        raise Unsupported(f"recursive function {callee}")
                    target = m.funcs.get(callee)
                    signature = m.decls.get(callee) if target is None else (target.ret, [t for t, _ in target.params])
                    if signature != (x.ty, x.extra["argty"]) or (target and target.section):
                        raise Unsupported(f"statically bound call signature does not match {callee}")
                if x.op == "ret":
                    if x.args: rets.append((x.args[0], pre + gb))
                    x = llparse.Inst(None, "br", None, [], {"targets": [cont]})
                body.append(x)
            copies.append((pre + gb, body))
            ancestry[pre + gb] = parents + (g.name,)
        head = insts[:k] + [llparse.Inst(None, "br", None, [], {"targets": [copies[0][0]]})]
        tail = insts[k + 1:]
        if call.res is not None:
            if not rets: raise Unsupported(f"{g.name} returns no value")
            tail = [llparse.Inst(call.res, "phi", call.ty, [v for v, _ in rets], {"blocks": [b for _, b in rets]})] + tail
        # successors of the split block now come from the continuation
        for _, b in f.blocks:
            for i in b:
                if i.op == "phi": i.extra["blocks"] = [cont if x == bname else x for x in i.extra["blocks"]]
        f.blocks[bi:bi + 1] = [(bname, head)] + copies + [(cont, tail)]


def clashing_call(call, g):
    """10.INIX-721: whether CALL has a different signature from G, the definition the library kept. It happens when two files
    instantiate a template on different structs of the same name (fx721a.metal, fx721b.metal): the metal linker keeps one instantiation, and LLVM casts
    the other file's arguments only when each is the same size as its parameter (fx_arity_b4). Otherwise the call stays as it is."""
    return call.ty != g.ret or len(call.args) != len(g.params) or any(t != pt for t, (pt, _) in zip(call.extra.get("argty", []), g.params))


def clash_result(call):
    """10.INIX-721: what such a call does on the Mac (Mac runs 42213501734, 42213505590, 42241568410; fx721 fx_arity_b1-b3, b5, f5): its result is
    undefined and nothing else changes. The stores before and after it are made. A store of the result is not (b5 leaves the bytes it had), and a
    fragment function returns 0 where it returns the result's words (f5). Here the call is dropped and the result is zero (the translator's undef);
    drop_undefined removes every store, memory copy and phi or select input that takes the result, and leaves the zero for the other users (a return)."""
    if call.res is None:   # dropped (call() ignores llvm.assume*); its sret pointers stay as arguments until drop_undefined has read them: the callee wrote nothing into those slots
        ptrs = [call.args[k] for k in call.extra.get("sret", []) if k < len(call.args)]
        return llparse.Inst(None, "call", None, ptrs, {"callee": "llvm.assume.inix721", "argty": ["ptr"] * len(ptrs), "flags": [], "undef_ptrs": bool(ptrs)})
    return llparse.Inst(call.res, "freeze", call.ty, [("const", call.ty, "zero", None)])


UNDEF_PASS = {"extractvalue", "extractelement", "freeze", "bitcast", "zext", "sext", "trunc", "fptrunc", "fpext", "uitofp", "sitofp", "fptoui", "fptosi"}
# 10.INIX-721 review: LLVM folds these to undef when an operand is undefined. No Mac run covers them.
UNDEF_BINARY = {"add", "sub", "mul", "xor", "and", "or", "shl", "fadd", "fsub", "fmul"}
# Calls that read or write nothing (Tx.call ignores them): they say nothing about the bytes of a slot.
IGNORED_CALLS = ("llvm.lifetime.", "llvm.dbg.", "llvm.assume", "llvm.experimental.noalias")


def drop_undefined(f, seeds):
    """10.INIX-721: F with the values in SEEDS undefined, as the Mac's compiler leaves them (clash_result). A value is undefined when it is a seed, a cast
    or an element of an undefined value, an insert, shuffle, phi or select whose inputs all are, or a load from a stack slot that only undefined values
    were written to, or that is the sret slot of a clashing call. An arithmetic op with an undefined operand (UNDEF_BINARY) is undefined. A store of an
    undefined value is removed, and so is a memory copy from such a slot. A phi or select input that is undefined takes another input of the same
    instruction when that one is a constant, a parameter or defined in the entry block (it then holds in every predecessor); otherwise it stays zero."""
    defs = {i.res: i for _, b in f.blocks for i in b if i.res}
    params = {n for _, n in f.params}
    und, slots = set(seeds), set()
    def u(o): return o[0] == "local" and o[1] in und
    def slot(p):   # the stack slot (alloca) a pointer points into
        while p[0] == "local" and p[1] in defs and defs[p[1]].op in ("getelementptr", "bitcast", "addrspacecast"): p = defs[p[1]].args[0]
        return p[1] if p[0] == "local" and p[1] in defs and defs[p[1]].op == "alloca" else None
    def copy_of(i): return i.op == "call" and i.extra["callee"].startswith(("llvm.memcpy.", "llvm.memmove."))
    changed = True
    while changed:
        changed = False
        writes, undefined = {}, {}
        def note(a, is_undef):
            r = slot(a) if a[0] == "local" else None
            if r is not None: writes[r] = writes.get(r, 0) + 1; undefined[r] = undefined.get(r, 0) + (1 if is_undef else 0)
        for _, b in f.blocks:
            for i in b:
                if i.op in ("getelementptr", "bitcast", "addrspacecast", "load", "alloca"): continue
                if i.op == "call" and i.extra.get("undef_ptrs"):
                    for a in i.args: note(a, True)   # the slot a dropped call should have filled
                    continue
                if i.op == "call" and i.extra["callee"].startswith(IGNORED_CALLS): continue
                if i.op == "store": note(i.args[1], u(i.args[0])); rest = i.args[:1]
                elif copy_of(i): src = slot(i.args[1]) if i.args[1][0] == "local" else None; note(i.args[0], src is not None and src in slots); rest = i.args[3:]
                else: rest = i.args
                for a in rest: note(a, False)   # a pointer used in any other way may be written through
        now = {r for r, n in writes.items() if undefined[r] == n}
        if now != slots: slots = now; changed = True
        for _, b in f.blocks:
            for i in b:
                if not i.res or i.res in und: continue
                if i.op in UNDEF_PASS: v = u(i.args[0])
                elif i.op in UNDEF_BINARY: v = u(i.args[0]) or u(i.args[1])
                elif i.op == "load": v = i.args[0][0] == "local" and slot(i.args[0]) in slots
                elif i.op in ("insertvalue", "insertelement"): v = u(i.args[0]) and u(i.args[1])
                elif i.op == "shufflevector": v = u(i.args[0]) and u(i.args[1])
                elif i.op == "phi": v = all(u(a) for a in i.args)
                elif i.op == "select": v = u(i.args[1]) and u(i.args[2])
                else: v = False
                if v: und.add(i.res); changed = True
    entry = {i.res for i in f.blocks[0][1] if i.res} if f.blocks else set()
    def keep(o): return o[0] == "const" or (o[0] == "local" and (o[1] in params or (o[1] in entry and o[1] not in und)))
    for _, b in f.blocks:
        out = []
        for i in b:
            if i.op == "call" and i.extra.get("undef_ptrs"): i.args = []; i.extra["argty"] = []; i.extra["undef_ptrs"] = False
            if i.op == "store" and u(i.args[0]): continue
            if copy_of(i) and i.args[1][0] == "local" and slot(i.args[1]) in slots: continue
            if i.op == "phi" and i.res not in und and any(u(a) for a in i.args):
                good = next((a for a in i.args if keep(a)), None)
                if good is not None: i.args = [good if u(a) else a for a in i.args]
            if i.op == "select" and i.res not in und and (u(i.args[1]) or u(i.args[2])):
                other = i.args[2] if u(i.args[1]) else i.args[1]
                if keep(other): i.args = [i.args[0], other, other]
            out.append(i)
        b[:] = out


def split_params(text):
    """The parameters of a `define` line, split at top-level commas."""
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch in "<[{(": depth += 1
        elif ch in ">]})": depth -= 1
        if ch == "," and depth == 0: out.append(cur.strip()); cur = ""
        else: cur += ch
    if cur.strip(): out.append(cur.strip())
    return out


ARG_LAYOUT = {"float": (4, 4), "<2 x float>": (8, 8), "<3 x float>": (16, 16), "<4 x float>": (16, 16), "<4 x half>": (8, 8), "half": (2, 2)}


def stitch_args(params):
    """How the kernel made for a [[stitchable]] function fills each parameter. Shared with the Mac's wrapper (scripts/metal-linux/stitch617.py): `pos` is the pixel centre, `color`
    the source texel, `tex` and `info` the two halves of a SwiftUI::Layer, `dev` a texture argument (the source again), and `arg` a value at a byte offset of buffer 0 (natural alignment, in order)."""
    out, off = [], 0
    for k, p in enumerate(params):
        ty = p.split(" noundef")[0].split(" returned")[0].rsplit(" %", 1)[0].strip()
        if k == 0: out.append(("pos", ty, 0))
        elif k == 1 and ty == "<4 x half>": out.append(("color", ty, 0))
        elif re.fullmatch(r'%"struct\.metal::texture2d(?:\.\d+)?"', ty): out.append(("tex", ty, 0))
        elif ty == "[5 x <2 x float>]": out.append(("info", ty, 0))
        elif ty.startswith("ptr addrspace(1)"): out.append(("dev", "ptr addrspace(1)", 0))
        elif ty in ARG_LAYOUT:
            sz, al = ARG_LAYOUT[ty]; off = -(-off // al) * al
            out.append(("arg", ty, off)); off += sz
        else: raise Unsupported(f"stitchable parameter {p}")
    return out


def stitch_kernel(text, name, m, visible):
    """A [[stitchable]] function has no stage of its own (SwiftUI stitches it into its own pipeline): append a kernel that runs it for every pixel, with
    texture 0 the source, texture 1 the result (a float2 result goes to buffer 3 instead), buffer 0 the arguments and buffer 1 the Layer's info.
    For the packed visible signature, bind the float parameters at buffer 0, the byte buffer at buffer 2 and the three textures at slots 2–4."""
    d = re.search(r"^define (.+?) @" + re.escape(name) + r"\((.*)\) ", text, re.M)
    if not d: raise Unsupported(f"stitchable function {name} not found")
    ret = d.group(1).split()[-3:] if d.group(1).endswith(">") else d.group(1).split()
    ret = " ".join(ret)
    if ret not in ("<4 x half>", "<2 x float>"): raise Unsupported(f"stitchable result {ret}")
    b = ["  %g = uitofp <2 x i32> %gid to <2 x float>", "  %pos = fadd <2 x float> %g, <float 5.000000e-01, float 5.000000e-01>"]
    call = []
    textures = []
    param_types = [ty for ty, _ in m.funcs[name].params]
    packed_types = [("vec", 2, llparse.FLOAT), ("vec", 4, ("half",)), ("ptr", 2)] + [("ptr", 1)] * 4
    # The packed visible signature carries a float parameter buffer, a byte buffer and three separate textures.
    # Keep the wrapper's source colour and output bindings at texture slots 0 and 1.
    packed = False
    if param_types == packed_types and len(visible) >= 3:
        inputs = [md_list(m, a) for a in md_list(m, visible[2])]
        packed_names = ["float2", "half4", "float", "uchar"] + ["__metal_texture_2d_t"] * 3
        packed = len(inputs) == len(packed_names) and all(
            a[:2] == [("int", k), ("str", "air.visible_input")]
            and md_kv(a[2:])[0].get("air.arg_type_name") == ("str", ty)
            for k, (a, ty) in enumerate(zip(inputs, packed_names))
        )
    if packed:
        params = [("pos", "<2 x float>", 0), ("color", "<4 x half>", 0)]
        textures = ["%stex0", "%stex1", "%stex2"]
    else:
        params = stitch_args(split_params(d.group(2)))
    for k, (how, ty, off) in enumerate(params):
        if how == "pos": call.append(f"<2 x float> %pos")
        elif how == "color":
            b += ["  %ct = call { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1) %t0, ptr addrspace(2) null, <2 x i32> %gid, <2 x i32> zeroinitializer, i32 0, i32 1)",
                  "  %c = extractvalue { <4 x half>, i8 } %ct, 0"]
            call.append("<4 x half> %c")
        elif how == "tex":
            if m.named[llparse.unname(ty)] != ("struct", (("ptr", 1),), False):
                raise Unsupported(f"stitchable texture layout {ty} requires a single ptr addrspace(1) field")
            value = f"%tx{k}"
            b.append(f"  {value} = insertvalue {ty} undef, ptr addrspace(1) %t0, 0")
            call.append(f"{ty} {value}")
        elif how == "info":
            b.append(f"  %inf = load {ty}, ptr addrspace(2) %info, align 8"); call.append(f"{ty} %inf")
        elif how == "dev": call.append("ptr addrspace(1) %t0")
        else:
            al = ARG_LAYOUT[ty][1]
            b += [f"  %p{k} = getelementptr inbounds i8, ptr addrspace(2) %args, i64 {off}", f"  %v{k} = load {ty}, ptr addrspace(2) %p{k}, align {al}"]
            call.append(f"{ty} %v{k}")
    if packed:
        call += ["ptr addrspace(2) %args", "ptr addrspace(1) %dev"]
        call += [f"ptr addrspace(1) {tex}" for tex in textures]
    b.append(f"  %r = call {ret} @{name}({', '.join(call)})")
    if ret == "<4 x half>": b.append("  call void @air.write_texture_2d.v4f16(ptr addrspace(1) %t1, <2 x i32> %gid, <4 x half> %r, i32 0, i32 2)")
    else:
        b += ["  %gx = extractelement <2 x i32> %gid, i64 0", "  %gy = extractelement <2 x i32> %gid, i64 1", "  %nx = extractelement <2 x i32> %ngrid, i64 0",
              "  %row = mul i32 %gy, %nx", "  %ix = add i32 %row, %gx", "  %ix6 = zext i32 %ix to i64", "  %dp = getelementptr inbounds <2 x float>, ptr addrspace(1) %dist, i64 %ix6",
              "  store <2 x float> %r, ptr addrspace(1) %dp, align 8"]
    n = max((int(x) for x in re.findall(r"^!(\d+) = ", text, re.M)), default=0) + 1
    tp = lambda ix, slot, sp, acc, nm, tn, sz: (f'!{{i32 {ix}, !"air.buffer", !"air.location_index", i32 {slot}, i32 1, !"{acc}", !"air.address_space", i32 {sp}, !"air.arg_type_size", i32 {sz}, '
                                                f'!"air.arg_type_align_size", i32 {sz}, !"air.arg_type_name", !"{tn}", !"air.arg_name", !"{nm}"}}')
    args = ['!{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<half, sample>", !"air.arg_name", !"src"}',
            '!{i32 1, !"air.texture", !"air.location_index", i32 1, i32 1, !"air.write", !"air.arg_type_name", !"texture2d<half, write>", !"air.arg_name", !"dst"}',
            tp(2, 0, 2, "air.read", "args", "uchar", 1), tp(3, 1, 2, "air.read", "info", "float2", 8), tp(4, 2, 1, "air.read_write", "dev", "uchar", 1), tp(5, 3, 1, "air.read_write", "dist", "float2", 8),
            '!{i32 6, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint2", !"air.arg_name", !"gid"}',
            '!{i32 7, !"air.threads_per_grid", !"air.arg_type_name", !"uint2", !"air.arg_name", !"ngrid"}']
    args += [f'!{{i32 {8 + j}, !"air.texture", !"air.location_index", i32 {2 + j}, i32 1, !"air.sample", '
             f'!"air.arg_type_name", !"texture2d<half, sample>", !"air.arg_name", !"stex{j}"}}' for j in range(len(textures))]
    mds = [f"!{n + j} = {a}" for j, a in enumerate(args)]
    k = n + len(args)
    mds += [f"!{k} = !{{}}", f"!{k + 1} = !{{{', '.join(f'!{n + j}' for j in range(len(args)))}}}", f"!{k + 2} = !{{ptr @inix_stitch, !{k}, !{k + 1}}}", f"!air.kernel = !{{!{k + 2}}}"]
    dec = []
    if "@air.read_texture_2d.v4f16(" not in text.split("define ", 1)[0] and "declare { <4 x half>, i8 } @air.read_texture_2d.v4f16(" not in text:
        dec.append("declare { <4 x half>, i8 } @air.read_texture_2d.v4f16(ptr addrspace(1), ptr addrspace(2), <2 x i32>, <2 x i32>, i32, i32)")
    if "declare void @air.write_texture_2d.v4f16(" not in text:
        dec.append("declare void @air.write_texture_2d.v4f16(ptr addrspace(1), <2 x i32>, <4 x half>, i32, i32)")
    extra = "".join(f", ptr addrspace(1) {tex}" for tex in textures)
    fn = [f"define void @inix_stitch(ptr addrspace(1) %t0, ptr addrspace(1) %t1, ptr addrspace(2) %args, ptr addrspace(2) %info, ptr addrspace(1) %dev, ptr addrspace(1) %dist, <2 x i32> %gid, <2 x i32> %ngrid{extra}) {{"]
    fn += b + ["  ret void", "}"]
    return text + "\n" + "\n".join(dec + fn + mds) + "\n", packed


@dataclass(frozen=True)
class StitchGraph:
    """Ordered (visible symbol, argument indices) nodes and the index of the output value.

    Indices refer to the graph parameters followed by the node results in order.
    A void node has no usable result. Use output=None for a void graph.
    """
    nodes: tuple[tuple[str, tuple[int, ...]], ...]
    output: int | None


def link_stitch_air(stage, libraries):
    """Join the stage and selected AIR modules before resolving graph symbols."""
    with tempfile.TemporaryDirectory() as tmp:
        inputs = []
        definitions, duplicates, visible = set(), set(), set()
        constant_types = {}
        for index, bitcode in enumerate(itertools.chain((stage,), libraries)):
            # LLVM can discard conflicting weak definitions during linking.
            module = llparse.parse(disasm(bitcode))
            validate_stitched_constants(module, constant_types)
            external_definitions = {
                name for name, fn in module.funcs.items()
                if fn.linkage not in ("internal", "private", "available_externally")
            }
            duplicates.update(definitions & external_definitions)
            visible.update(visible_symbols(module))
            definitions.update(external_definitions)
            path = os.path.join(tmp, f"{index}.bc")
            with open(path, "wb") as fh:
                fh.write(bitcode)
            inputs.append(path)
        duplicate_visible = duplicates & visible
        if duplicate_visible:
            raise Unsupported(f"duplicate visible definition for {min(duplicate_visible)}")
        linker = os.environ.get("INIX_LLVM_LINK", "llvm-link")
        try:
            result = subprocess.run([linker, *inputs, "-o", "-"], capture_output=True)
        except OSError as e:
            raise Unsupported(f"llvm-link: {e}") from e
        # LLVM warns and still emits bitcode when AIR targets or data layouts differ.
        if result.returncode or result.stderr:
            raise Unsupported("llvm-link: " + result.stderr.decode(errors="replace")[:500])
        return result.stdout


def visible_symbols(m):
    return {m.md[ref][0][1] for ref in m.named_md.get("air.visible", [])
            if m.md[ref] and m.md[ref][0][0] == "global"}


def function_constants(m):
    for ref in m.named_md.get("air.function_constants", []):
        node = m.md[ref]
        yield node[0][1], node[1][1], node[2][1], node[3][1]   # global, type name, name, index


def validate_stitched_constants(m, types):
    indices = {}
    for g, ty, _, ix in function_constants(m):
        if g not in m.globals:
            raise Unsupported(f"function constant index {ix} has no AIR global")
        previous_index = indices.setdefault(g, ix)
        if previous_index != ix:
            low, high = sorted((previous_index, ix))
            raise Unsupported(f"function constant @{g} has conflicting indices {low} and {high}")
        storage = m.globals[g]["ty"]
        previous, previous_storage = types.setdefault(ix, (ty, storage))
        if (previous, previous_storage) != (ty, storage):
            raise Unsupported(f"function constant index {ix} has conflicting types or widths: "
                              f"{previous} {previous_storage} and {ty} {storage}")


def global_constructors(m):
    g = m.globals.get("llvm.global_ctors")
    if g and g["init"] and g["init"][2] == "array":
        for e in g["init"][3]:
            fn = e[3][1]
            if fn[0] == "global":
                yield fn[1]


def define_stitch_graphs(m, graphs):
    """Resolve explicit visible references with typed calls for the AIR inliner."""
    visible = visible_symbols(m)

    for name, graph in graphs.items():
        if not name.endswith(VISIBLE_REF_SUFFIX) or name not in m.decls or name in m.funcs:
            raise Unsupported(f"stitch graph {name} requires a visible function declaration")
        ret, params = m.decls[name]
        fn = llparse.Func(name, ret, [(ty, f"arg{i}") for i, ty in enumerate(params)])
        fn.section = None
        values = [(ty, ("local", arg)) for ty, arg in fn.params]
        body = []

        def value(index):
            if type(index) is not int or not 0 <= index < len(values):
                raise Unsupported(f"stitch graph {name} has unavailable value {index}")
            ty, op = values[index]
            if ty == llparse.VOID:
                raise Unsupported(f"stitch graph {name} references void value {index}")
            return ty, op

        for symbol, inputs in graph.nodes:
            target = m.funcs.get(symbol)
            if symbol not in visible or target is None or target.section:
                raise Unsupported(f"stitch graph {name} requires a visible definition for {symbol}")
            args = [value(index) for index in inputs]
            types = [ty for ty, _ in args]
            if types != [ty for ty, _ in target.params]:
                raise Unsupported(f"stitch graph {name} arguments do not match {symbol}")
            result = f"node{len(values)}" if target.ret != llparse.VOID else None
            body.append(llparse.Inst(result, "call", target.ret, [op for _, op in args],
                                     {"callee": symbol, "argty": types, "flags": [], "sret": []}))
            values.append((target.ret, ("local", result)))

        output_type, output = (llparse.VOID, None) if graph.output is None else value(graph.output)
        if output_type != ret:
            raise Unsupported(f"stitch graph {name} output does not match its declaration")
        body.append(llparse.Inst(None, "ret", ret, [] if output is None else [output]))
        fn.blocks = [("entry", body)]
        m.funcs[name] = fn
        del m.decls[name]


def validate_stitched_calls(m, roots, *, allow_visible_calls=False, guard_visible_refs=False):
    """Validate reachable signatures, recursion and any remaining visible dispatch."""
    dependencies = TopologicalSorter()
    pending, seen = list(roots), set()
    while pending:
        name = pending.pop()
        fn = m.funcs.get(name)
        if fn is None:
            raise Unsupported(f"static initialiser {name} must be a defined void function with no arguments")
        if fn.name in seen:
            continue
        seen.add(fn.name)
        dependencies.add(fn.name)
        for _, block in fn.blocks:
            for inst in block:
                if inst.op == "icall" and not allow_visible_calls:
                    raise Unsupported("stitched stage uses an indirect function call")
                if inst.op != "call":
                    continue
                callee = inst.extra["callee"]
                if callee.startswith("air.get_function_pointer") and not allow_visible_calls:
                    raise Unsupported("stitched stage uses a visible function table")
                target = m.funcs.get(callee)
                if target is None or target.section:
                    if callee.endswith(VISIBLE_REF_SUFFIX) and not guard_visible_refs:
                        raise Unsupported(f"stitched stage has unresolved visible reference {callee}")
                    continue
                if clashing_call(inst, target):
                    raise Unsupported(f"stitched stage call signature does not match {callee}")
                dependencies.add(fn.name, callee)
                pending.append(callee)
    try:
        dependencies.prepare()
    except CycleError as e:
        raise Unsupported(f"stitched stage has recursive call to {e.args[1][0]}") from e


VISIBLE_TABLE_LOOKUP = "air.get_function_pointer_visible_function_table"


def has_conditional_table(m, root):
    """Whether a function constant decides if ROOT has one of its visible function table arguments."""
    return any(len(info) > 3 and info[1] == ("str", "air.function_constant") and info[3] == ("str", "air.visible_function_table")
               for info in entry_info(m, root)[2])


def lower_visible_calls(m, root, symbols, *, optional=False, unlinked=False):
    """Lower AIR table calls to typed dispatch helpers for the existing inliner.

    unlinked: the pipeline links no visible function. Metal makes such a pipeline when a function constant leaves the table argument out, so the
    calls become the error path. The runtime refuses a draw that has the table switched on and none bound."""
    stage, _, inputs = entry_info(m, root)
    fn = m.funcs[root]
    tables, conditional = {}, set()
    occupied = set()
    for info in inputs:
        guarded = len(info) > 3 and info[1] == ("str", "air.function_constant")
        if guarded:
            info = info[:1] + info[3:]
        if len(info) < 2:
            continue
        if info[1] != ("str", "air.visible_function_table"):
            attrs, _ = md_kv(info)
            loc = attrs.get("air.location_index", ())
            if info[1] in (("str", "air.buffer"), ("str", "air.indirect_buffer")) and loc and loc[0] == "int":
                occupied.add(loc[1])
            continue
        attrs, _ = md_kv(info)
        loc = attrs.get("air.location_index", ())
        arg = info[0][1]
        if (not loc or loc[0] != "int" or not 0 <= loc[1] < 31 or
                not 0 <= arg < len(fn.params) or loc[1] in tables.values()):
            raise Unsupported("invalid visible function table buffer index")
        tables[fn.params[arg][1]] = loc[1]
        if guarded: conditional.add(fn.params[arg][1])
    if occupied.intersection(tables.values()):
        raise Unsupported("visible function table overlaps a buffer binding")

    visible = visible_symbols(m)
    targets = [m.funcs.get(name) for name in symbols]
    for name, target in zip(symbols, targets):
        if target is None or target.section or name not in visible or target.name == root:
            raise Unsupported(f"missing visible definition for {name}")

    lookup_prefix = VISIBLE_TABLE_LOOKUP
    definitions = {i.res: i for _, block in fn.blocks for i in block if i.res is not None}
    consumed, used, helpers = set(), {}, {}
    u32 = ("int", 32)
    for _, block in fn.blocks:
        for k, i in enumerate(block):
            types = i.extra.get("argty", [])
            if i.op == "icall" and i.args[0][0] == "local":
                pointer = definitions.get(i.args[0][1])
                casts = []
                while pointer and pointer.op == "bitcast" and pointer.args[0][0] == "local" and pointer.res not in casts:
                    casts.append(pointer.res)
                    pointer = definitions.get(pointer.args[0][1])
                if not pointer or pointer.op != "call" or not pointer.extra["callee"].startswith(lookup_prefix):
                    continue
                args = pointer.args + i.args[1:]
                types = pointer.extra["argty"] + types
                consumed.update(casts + [pointer.res])
            elif i.op == "call" and i.extra["callee"].startswith("air.call_visible_function"):
                args = i.args
                # Some producers pass the result of a table lookup instead of table and index.
                pointer = definitions.get(args[0][1]) if args and args[0][0] == "local" else None
                if pointer and pointer.op == "call" and pointer.extra["callee"].startswith(lookup_prefix):
                    args = pointer.args + args[1:]
                    types = pointer.extra["argty"] + types[1:]
                    consumed.add(pointer.res)
            else:
                continue

            if (len(types) < 2 or len(args) != len(types) or types[0] != ("ptr", 1) or
                    types[1] not in (u32, ("int", 64)) or args[0][0] != "local" or args[0][1] not in tables):
                raise Unsupported("visible call requires a stage table argument and an integer index")
            table = args[0][1]
            if unlinked and table not in conditional:
                raise Unsupported("visible function table lookup requires a linked stage")
            used[table] = tables[table]
            signature = (i.ty, tuple(types))
            if signature not in helpers:
                compatible = [(n, f) for n, f in enumerate(targets, 1)
                              if f.ret == i.ty and tuple(t for t, _ in f.params) == signature[1][2:]]
                if not compatible and not unlinked:
                    raise Unsupported("no linked visible function matches the call signature")
                helper = f"inix.visible.dispatch.{len(helpers)}"
                if helper in m.funcs or helper in m.decls:
                    raise Unsupported(f"reserved function name {helper}")
                helpers[signature] = helper
                dispatch = llparse.Func(helper, i.ty, [(ty, f"a{j}") for j, ty in enumerate(types)])
                dispatch.section = None
                params = [("local", name) for _, name in dispatch.params]
                lookup = llparse.Inst("id", "call", u32, params[:2],
                                      {"callee": "inix.visible.lookup", "argty": types[:2], "visible_lookup": True})
                cases = [(n, f"case{n}") for n, _ in compatible]
                dispatch.blocks = [("entry", [lookup, llparse.Inst(None, "switch", None, [("local", "id")],
                                                              {"src": u32, "cases": cases, "default": "invalid"})])]
                result = None if i.ty == llparse.VOID else "result"
                for (n, target), (_, label) in zip(compatible, cases):
                    value = f"{result}{n}" if result else None
                    call = llparse.Inst(value, "call", i.ty, params[2:], {"callee": target.name, "argty": types[2:]})
                    dispatch.blocks.append((label, [call, llparse.Inst(None, "ret", i.ty,
                                                                        [("local", value)] if value else [])]))
                error = llparse.Inst(None, "call", llparse.VOID, params[:1], {"callee": "inix.visible.invalid", "visible_invalid": True})
                zero = [("const", i.ty, "zero", None)] if result else []
                dispatch.blocks.append(("invalid", [error, llparse.Inst(None, "ret", i.ty, zero)]))
                llparse.lower_switches(dispatch)
                m.funcs[helper] = dispatch
            block[k] = llparse.Inst(i.res, "call", i.ty, args, {"callee": helpers[signature], "argty": types})
    if not used:
        if optional: return {}
        raise Unsupported("linked stage has no dynamic visible function calls")
    if stage not in ("kernel", "vertex", "fragment") or (stage == "vertex" and patch_info(m, root)):
        raise Unsupported(f"visible function calls are unavailable for this {stage} stage")
    for _, block in fn.blocks:
        block[:] = [i for i in block if i.res not in consumed]
        if any(a[0] == "local" and a[1] in consumed for i in block for a in i.args):
            raise Unsupported("visible function pointer escapes its call")
    return used


def define_linked_visible_refs(m, linked):
    """Bind the pipeline's link names to visible AIR definitions."""
    visible = visible_symbols(m)
    graphs = {}
    for name, symbol in linked:
        target = m.funcs.get(symbol)
        if symbol not in visible or target is None or target.section:
            raise Unsupported(f"missing visible definition for {symbol}")
        ref = name + VISIBLE_REF_SUFFIX
        if ref not in m.decls:
            continue
        if ref in graphs:
            raise Unsupported(f"duplicate linked visible reference {name}")
        ret, params = m.decls[ref]
        if ret != target.ret or params != [ty for ty, _ in target.params]:
            raise Unsupported(f"linked visible reference {name} has a different signature from {symbol}")
        graphs[ref] = StitchGraph(((symbol, tuple(range(len(params)))),), None if ret == llparse.VOID else len(params))
    define_stitch_graphs(m, graphs)
    return bool(graphs)


def translate(bc, *, stitch_graphs=None, stitch_libraries=(), implicit_tile_imageblock=False, visible_functions=(), linked_visible=()):
    """Translate one staged AIR function and any explicit stitch graphs to SPIR-V.

    Map visible reference declaration names to StitchGraph values in stitch_graphs.
    Supply extra AIR bitcode modules in stitch_libraries when definitions are separate.
    linked_visible maps pipeline link names to symbols in those modules.
    """
    if stitch_libraries:
        if not stitch_graphs and not visible_functions and not linked_visible:
            raise Unsupported("extra AIR libraries require explicit linkage")
        bc = link_stitch_air(bc, stitch_libraries)
    text = disasm(bc)
    m = llparse.parse(text)
    packed = False
    if stitch_graphs:
        if not any(m.named_md.get(key) for key in STAGES):
            raise Unsupported("stitch graphs require a staged AIR entry point")
        validate_stitched_constants(m, {})
        for name, _ in linked_visible:
            if name + VISIBLE_REF_SUFFIX in stitch_graphs:
                raise Unsupported(f"duplicate linked visible reference {name}")
        define_stitch_graphs(m, stitch_graphs)
    guard_visible_refs = define_linked_visible_refs(m, linked_visible)
    if linked_visible:
        visible_functions = [symbol for _, symbol in linked_visible]
    if not any(m.named_md.get(key) for key in STAGES) and m.named_md.get("air.visible"):
        vis = [m.md[r] for r in m.named_md["air.visible"] if m.md[r] and m.md[r][0][0] == "global"]
        if len(vis) == 1:
            wrapper, packed = stitch_kernel(text, vis[0][0][1], m, vis[0])
            m = llparse.parse(wrapper)
    entries = [n for n in m.funcs if not m.funcs[n].section]
    names = [n for n in entries if not n.startswith("_GLOBAL__")]
    visible_tables = {}
    staged_names = {m.md[r][0][1] for key in STAGES for r in m.named_md.get(key, []) if m.md[r] and m.md[r][0][0] == "global"}
    unlinked = not visible_functions and any(has_conditional_table(m, n) for n in names if n in staged_names)
    if len(names) > 1 or stitch_graphs or visible_functions or linked_visible or unlinked:   # helper functions Apple's compiler left out of line: inline them into the stage function
        stage_fns = [n for n in names if n in staged_names]
        if len(stage_fns) != 1: raise Unsupported(f"module defines {names}")
        roots = stage_fns
        stitched = bool(stitch_graphs or visible_functions or linked_visible)
        if stitched:
            roots = stage_fns + list(global_constructors(m))
            # Check signatures and recursion before inlining. Helper arguments can resolve visible calls.
            validate_stitched_calls(m, roots, allow_visible_calls=True, guard_visible_refs=True)
        if visible_functions or unlinked:
            # Expose stage arguments to the table lowering by inlining local helper calls first.
            inline_calls(m, stage_fns[0], prefix="vftinl")
            visible_tables = lower_visible_calls(m, stage_fns[0], visible_functions,
                                                 optional=guard_visible_refs or bool(stitch_graphs) or unlinked, unlinked=unlinked)
        for root in roots:
            inline_calls(m, root)
        if stitched:
            validate_stitched_calls(m, roots, guard_visible_refs=guard_visible_refs)
        names = stage_fns
    if len(names) != 1: raise Unsupported(f"module defines {names}")
    # The generated destination is the only storage descriptor in the packed wrapper.
    tx = Tx(m, names[0], stitch_storage_output="t1" if packed else None,
            implicit_tile_imageblock=implicit_tile_imageblock)
    tx.visible_tables = visible_tables
    tx.guard_visible_refs = guard_visible_refs
    if guard_visible_refs: tx.refl.append("linked_visible")
    text, refl, varyings = tx.run()
    return text, refl, varyings, tx.stage, tx


def write_msaa_resolve(out, storage_format):
    """Build a resolve kernel for a 2D MSAA source and a single-sample storage view."""
    if storage_format == "Rgba16f":
        name = "inix_resolve_rgba16f"
        sum_type = "<4 x float>"
        start = """  %seed = call <4 x float> @air.read_texture_2d_ms.v4f32(ptr addrspace(1) %src, ptr addrspace(2) null, <2 x i32> %xy, i32 0, i32 1)
"""
        first_index, seed = 1, "%seed"
        residual = "  %error = phi <4 x float> [ zeroinitializer, %start ], [ %remaining, %sample ]\n"

        def two_sum(a, b, high, low):
            return f"""  %{high} = fadd <4 x float> %{a}, %{b}
  %{high}_b = fsub <4 x float> %{high}, %{a}
  %{high}_a = fsub <4 x float> %{high}, %{high}_b
  %{high}_da = fsub <4 x float> %{a}, %{high}_a
  %{high}_db = fsub <4 x float> %{b}, %{high}_b
  %{low} = fadd <4 x float> %{high}_da, %{high}_db
"""

        # TwoSum retains the rounding error. Renormalise the pair after each sample
        # to keep the correction small enough to represent exactly for half inputs.
        # Keep the plain result for non-finite sums and zero corrections.
        # This also preserves a negative zero when all samples are negative zero.
        accumulate = two_sum("sum", "colour", "added", "lost") + """  %correction = fadd <4 x float> %error, %lost
  %added_bits = bitcast <4 x float> %added to <4 x i32>
  %added_mag = and <4 x i32> %added_bits, splat (i32 2147483647)
  %is_finite = icmp ult <4 x i32> %added_mag, splat (i32 2139095040)
  %nonzero = fcmp one <4 x float> %correction, zeroinitializer
  %apply = and <4 x i1> %is_finite, %nonzero
""" + two_sum("added", "correction", "adjusted", "remainder") + """  %total = select <4 x i1> %apply, <4 x float> %adjusted, <4 x float> %added
  %remaining = select <4 x i1> %apply, <4 x float> %remainder, <4 x float> zeroinitializer
"""
        # Vulkan sample counts are powers of two. Negate the float exponent for an exact reciprocal.
        # Round magnitude ties up as in the fx719 Mac capture, unless the residual
        # places the exact mean below the midpoint.
        # Pass exact half values to the storage image so its conversion cannot change the rounding.
        finish = f"""  %count_float = uitofp i32 %count to float
  %count_bits = bitcast float %count_float to i32
  %scale_bits = sub i32 {0x7F000000}, %count_bits
  %scale = bitcast i32 %scale_bits to float
  %first = insertelement <4 x float> undef, float %scale, i32 0
  %scales = shufflevector <4 x float> %first, <4 x float> undef, <4 x i32> zeroinitializer
  %mean = fmul <4 x float> %total, %scales
  %bits = bitcast <4 x float> %mean to <4 x i32>
  %sign = and <4 x i32> %bits, splat (i32 -2147483648)
  %mag = and <4 x i32> %bits, splat (i32 2147483647)
  %error_bits = bitcast <4 x float> %remaining to <4 x i32>
  %mag_error_bits = xor <4 x i32> %error_bits, %sign
  %mag_error = bitcast <4 x i32> %mag_error_bits to <4 x float>
  %below = fcmp olt <4 x float> %mag_error, zeroinitializer
  %bias = select <4 x i1> %below, <4 x i32> splat (i32 4095), <4 x i32> splat (i32 4096)
  %biased = add <4 x i32> %mag, %bias
  %normal = and <4 x i32> %biased, splat (i32 -8192)
  %subnormal = icmp ult <4 x i32> %mag, splat (i32 {0x38800000})
  %small = select <4 x i1> %subnormal, <4 x i32> %mag, <4 x i32> zeroinitializer
  %small_float = bitcast <4 x i32> %small to <4 x float>
  %units = fmul <4 x float> %small_float, splat (float 16777216.0)
  %whole = fptoui <4 x float> %units to <4 x i32>
  %whole_float = uitofp <4 x i32> %whole to <4 x float>
  %fraction = fsub <4 x float> %units, %whole_float
  %above_half = fcmp ogt <4 x float> %fraction, splat (float 0.5)
  %half_tie = fcmp oeq <4 x float> %fraction, splat (float 0.5)
  %at_or_above = xor <4 x i1> %below, splat (i1 true)
  %tie_up = and <4 x i1> %half_tie, %at_or_above
  %round_up = or <4 x i1> %above_half, %tie_up
  %increment = zext <4 x i1> %round_up to <4 x i32>
  %sub_int = add <4 x i32> %whole, %increment
  %sub_wide = uitofp <4 x i32> %sub_int to <4 x float>
  %sub = fmul <4 x float> %sub_wide, splat (float 0x3e70000000000000)
  %sub_bits = bitcast <4 x float> %sub to <4 x i32>
  %finite = select <4 x i1> %subnormal, <4 x i32> %sub_bits, <4 x i32> %normal
  %special = icmp uge <4 x i32> %mag, splat (i32 {0x7F800000})
  %rounded = select <4 x i1> %special, <4 x i32> %mag, <4 x i32> %finite
  %signed = or <4 x i32> %rounded, %sign
  %pixel = bitcast <4 x i32> %signed to <4 x float>
"""
    else:
        name = "inix_resolve_unorm8"
        sum_type = "<4 x i32>"
        start, residual = "", ""
        first_index, seed = 0, "zeroinitializer"
        accumulate = """  %scaled = fmul <4 x float> %colour, <float 255.0, float 255.0, float 255.0, float 255.0>
  %biased = fadd <4 x float> %scaled, <float 0.5, float 0.5, float 0.5, float 0.5>
  %bytes = fptoui <4 x float> %biased to <4 x i32>
  %total = add <4 x i32> %sum, %bytes
"""
        finish = """  %first = insertelement <4 x i32> undef, i32 %count, i32 0
  %counts = shufflevector <4 x i32> %first, <4 x i32> undef, <4 x i32> zeroinitializer
  %half = lshr <4 x i32> %counts, <i32 1, i32 1, i32 1, i32 1>
  %numerator = add <4 x i32> %total, %half
  %rounded = udiv <4 x i32> %numerator, %counts
  %wide = uitofp <4 x i32> %rounded to <4 x float>
  %pixel = fdiv <4 x float> %wide, <float 255.0, float 255.0, float 255.0, float 255.0>
"""
    module = llparse.parse(f"""
define void @{name}(ptr addrspace(1) %src, ptr addrspace(1) %dst, <2 x i32> %xy) {{
entry:
  %w = call i32 @air.get_width_texture_2d_ms(ptr addrspace(1) %src)
  %h = call i32 @air.get_height_texture_2d_ms(ptr addrspace(1) %src)
  %x = extractelement <2 x i32> %xy, i32 0
  %y = extractelement <2 x i32> %xy, i32 1
  %xok = icmp ult i32 %x, %w
  %yok = icmp ult i32 %y, %h
  %inside = and i1 %xok, %yok
  br i1 %inside, label %start, label %exit
start:
  %count = call i32 @air.get_num_samples_texture_2d_ms(ptr addrspace(1) %src)
{start}  br label %sample
sample:
  %index = phi i32 [ {first_index}, %start ], [ %next, %sample ]
  %sum = phi {sum_type} [ {seed}, %start ], [ %total, %sample ]
{residual}  %colour = call <4 x float> @air.read_texture_2d_ms.v4f32(ptr addrspace(1) %src, ptr addrspace(2) null, <2 x i32> %xy, i32 %index, i32 1)
{accumulate}  %next = add i32 %index, 1
  %more = icmp ult i32 %next, %count
  br i1 %more, label %sample, label %write
write:
{finish}  call void @air.write_texture_2d.v4f32(ptr addrspace(1) %dst, <2 x i32> %xy, <4 x float> %pixel, i32 0, i32 2)
  br label %exit
exit:
  ret void
}}
!air.kernel = !{{!0}}
!0 = !{{ptr @{name}, !1, !2}}
!1 = !{{}}
!2 = !{{!3, !4, !5}}
!3 = !{{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read", !"air.arg_type_name", !"texture2d_ms<float, read>", !"air.arg_name", !"src"}}
!4 = !{{i32 1, !"air.texture", !"air.location_index", i32 1, i32 1, !"air.write", !"air.arg_type_name", !"texture2d<float, write>", !"air.arg_name", !"dst"}}
!5 = !{{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint2", !"air.arg_name", !"xy"}}
""")
    # The fixed kernel accesses only the bound images and the loop uses the source sample count.
    # Its argument table has no arena bounds or report buffer.
    shader, reflection, _ = Tx(module, name, storage_image_format=storage_format,
                               instrument_safety=False).run()
    os.makedirs(out, exist_ok=True)
    filename = name + ".spv"
    assemble(shader, os.path.join(out, filename))
    with open(os.path.join(out, "library.txt"), "w") as manifest:
        manifest.write(f"function {name} kernel {filename}\n")
        manifest.writelines(f"  {line}\n" for line in reflection)


def write_tile_msaa_extract(out):
    """Build a compute kernel that copies all samples of a 2D MSAA texture into the tile staging image."""
    name = "inix_tile_msaa_extract"
    module = llparse.parse(f"""
%Block = type {{ ptr addrspace(4) }}
define void @{name}(%Block %block, ptr addrspace(1) %src, <2 x i16> %local, <2 x i32> %xy) {{
entry:
  %w = call i32 @air.get_width_texture_2d_ms(ptr addrspace(1) %src)
  %h = call i32 @air.get_height_texture_2d_ms(ptr addrspace(1) %src)
  %x = extractelement <2 x i32> %xy, i32 0
  %y = extractelement <2 x i32> %xy, i32 1
  %xok = icmp ult i32 %x, %w
  %yok = icmp ult i32 %y, %h
  %inside = and i1 %xok, %yok
  br i1 %inside, label %start, label %exit
start:
  %count = call i32 @air.get_num_samples_texture_2d_ms(ptr addrspace(1) %src)
  br label %sample
sample:
  %index = phi i32 [ 0, %start ], [ %next, %sample ]
  %colour = call <4 x half> @air.read_texture_2d_ms.v4f16(ptr addrspace(1) %src, ptr addrspace(2) null, <2 x i32> %xy, i32 %index, i32 1)
  %s16 = trunc i32 %index to i16
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %colour, i32 0, <2 x i16> %local, i32 0, i16 %s16)
  %next = add i32 %index, 1
  %more = icmp ult i32 %next, %count
  br i1 %more, label %sample, label %exit
exit:
  ret void
}}
!air.kernel = !{{!0}}
!0 = !{{ptr @{name}, !1, !2}}
!1 = !{{}}
!2 = !{{!3, !4, !5, !6}}
!3 = !{{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !7, !"air.arg_type_align_size", i32 8}}
!4 = !{{i32 1, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read", !"air.arg_type_name", !"texture2d_ms<half, read>", !"air.arg_name", !"src"}}
!5 = !{{i32 2, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2", !"air.arg_name", !"local"}}
!6 = !{{i32 3, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint2", !"air.arg_name", !"xy"}}
!7 = !{{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}}
""")
    shader, reflection, _ = Tx(module, name, implicit_tile_imageblock=True,
                               instrument_safety=False).run()
    os.makedirs(out, exist_ok=True)
    filename = name + ".spv"
    assemble(shader, os.path.join(out, filename))
    with open(os.path.join(out, "library.txt"), "w") as manifest:
        manifest.write(f"function {name} kernel {filename}\n")
        manifest.writelines(f"  {line}\n" for line in reflection)


def write_tile_msaa_scatter(out):
    """Build a fullscreen vertex/fragment shader pair that writes per-sample tile staging bits to an MSAA attachment."""
    vs = Spv()
    vs.caps = {"Shader"}
    vs_main = vs.id("main")
    v4f = ("vec", 4, SF32)
    vid_var = vs.var("Input", SU32, "vid")
    vs.annot.append(f"OpDecorate {vid_var} BuiltIn VertexIndex")
    pos_var = vs.var("Output", v4f, "pos")
    vs.annot.append(f"OpDecorate {pos_var} BuiltIn Position")
    code = []
    def vop(ty, name, *a):
        r = vs.id(); code.append(f"{r} = {name} {vs.t(ty)} {' '.join(a)}"); return r
    vid = vop(SU32, "OpLoad", vid_var)
    is1 = vop(SB, "OpIEqual", vid, vs.c(SU32, 1))
    is2 = vop(SB, "OpIEqual", vid, vs.c(SU32, 2))
    x = vop(SF32, "OpSelect", is1, vs.c(SF32, 3.0), vs.c(SF32, -1.0))
    y = vop(SF32, "OpSelect", is2, vs.c(SF32, 3.0), vs.c(SF32, -1.0))
    pos = vop(v4f, "OpCompositeConstruct", x, y, vs.c(SF32, 0.0), vs.c(SF32, 1.0))
    code.append(f"OpStore {pos_var} {pos}")
    ft = vs.t(("fn", ("void",), ()))
    vs.func_text = [f"{vs_main} = OpFunction {vs.t(('void',))} None {ft}", "%entry = OpLabel"] + code + ["OpReturn", "OpFunctionEnd"]
    vs_text = vs.text("Vertex", vs_main).replace("OpMemoryModel PhysicalStorageBuffer64 GLSL450", "OpMemoryModel Logical GLSL450")

    fs = Spv()
    fs.caps = {"Shader", "SampleRateShading", "StorageImageExtendedFormats"}
    fs_main = fs.id("main")
    fs.modes.append(f"OpExecutionMode {fs_main} OriginUpperLeft")
    v2f = ("vec", 2, SF32)
    v2u = ("vec", 2, SU32)
    v3u = ("vec", 3, SU32)
    v4u = ("vec", 4, SU32)
    img_ty = ("formatted_image", SU32, "Rgba16ui", 1)
    fc_var = fs.var("Input", v4f, "fragcoord")
    fs.annot.append(f"OpDecorate {fc_var} BuiltIn FragCoord")
    sid_var = fs.var("Input", SU32, "sampleid")
    fs.annot.append(f"OpDecorate {sid_var} BuiltIn SampleId")
    fs.annot.append(f"OpDecorate {sid_var} Flat")
    out_var = fs.var("Output", v4f, "colour")
    fs.annot.append(f"OpDecorate {out_var} Location 0")
    img_var = fs.var("UniformConstant", img_ty, "tileimage")
    fs.annot += [f"OpDecorate {img_var} DescriptorSet 1", f"OpDecorate {img_var} Binding 0",
                 f"OpDecorate {img_var} NonWritable"]
    fcode = []
    def fop(ty, name, *a):
        r = fs.id(); fcode.append(f"{r} = {name} {fs.t(ty)} {' '.join(a)}"); return r
    fc = fop(v4f, "OpLoad", fc_var)
    xyf = fop(v2f, "OpVectorShuffle", fc, fc, "0", "1")
    xy = fop(v2u, "OpConvertFToU", xyf)
    sid = fop(SU32, "OpLoad", sid_var)
    coords = fop(v3u, "OpCompositeConstruct", xy, sid)
    img = fop(img_ty, "OpLoad", img_var)
    bits = fop(v4u, "OpImageRead", img, coords)
    c0 = fop(SU32, "OpCompositeExtract", bits, "0")
    c1 = fop(SU32, "OpCompositeExtract", bits, "1")
    c2 = fop(SU32, "OpCompositeExtract", bits, "2")
    c3 = fop(SU32, "OpCompositeExtract", bits, "3")
    rg_hi = fop(SU32, "OpShiftLeftLogical", c1, fs.c(SU32, 16))
    rg_pk = fop(SU32, "OpBitwiseOr", c0, rg_hi)
    ba_hi = fop(SU32, "OpShiftLeftLogical", c3, fs.c(SU32, 16))
    ba_pk = fop(SU32, "OpBitwiseOr", c2, ba_hi)
    rg = fop(v2f, "OpExtInst", "%glsl", "UnpackHalf2x16", rg_pk)
    ba = fop(v2f, "OpExtInst", "%glsl", "UnpackHalf2x16", ba_pk)
    colour = fop(v4f, "OpVectorShuffle", rg, ba, "0", "1", "2", "3")
    fcode.append(f"OpStore {out_var} {colour}")
    fft = fs.t(("fn", ("void",), ()))
    fs.func_text = [f"{fs_main} = OpFunction {fs.t(('void',))} None {fft}", "%entry = OpLabel"] + fcode + ["OpReturn", "OpFunctionEnd"]
    fs_text = fs.text("Fragment", fs_main).replace("OpMemoryModel PhysicalStorageBuffer64 GLSL450", "OpMemoryModel Logical GLSL450")

    os.makedirs(out, exist_ok=True)
    assemble(vs_text, os.path.join(out, "inix_tile_msaa_scatter_vs.spv"))
    assemble(fs_text, os.path.join(out, "inix_tile_msaa_scatter_fs.spv"))
    with open(os.path.join(out, "library.txt"), "w") as manifest:
        manifest.write("function inix_tile_msaa_scatter_vs vertex inix_tile_msaa_scatter_vs.spv\n")
        manifest.write("function inix_tile_msaa_scatter_fs fragment inix_tile_msaa_scatter_fs.spv\n")


def main(argv):
    resolve_formats = {"--resolve-unorm8": None, "--resolve-rgba8": "Rgba8", "--resolve-rgba16f": "Rgba16f"}
    if len(argv) == 3 and argv[1] in resolve_formats:
        write_msaa_resolve(argv[2], resolve_formats[argv[1]])
        return 0
    if len(argv) == 3 and argv[1] == "--tile-msaa-extract":
        write_tile_msaa_extract(argv[2])
        return 0
    if len(argv) == 3 and argv[1] == "--tile-msaa-scatter":
        write_tile_msaa_scatter(argv[2])
        return 0
    import metal
    if len(argv) == 4 and argv[1] in ("--stitch-lib", "--stitch-stage", "--visible-stage"):
        sys.modules.setdefault("air2spv", sys.modules[__name__])
        import stitch_runtime
        try:
            stitch_runtime.compile(*argv[1:])
        except (Unsupported, llparse.ParseError, metal.Unsupported, ValueError, KeyError, OSError, struct.error) as e:
            print(str(e), file=sys.stderr)
            return 1
        return 0
    if len(argv) == 4 and argv[1] == "--implicit-tile-imageblock":
        with open(argv[2], "rb") as library:
            out = Path(argv[3])
            # A previous runtime translation may have linked this path to its cache.
            if out.is_symlink():
                out.unlink()
            out.mkdir(parents=True, exist_ok=True)
            print("\n".join(translate_lib(library.read(), out, implicit_tile_imageblock=True)))
        return 0
    if argv[1] == "--asm":
        lib = metal.parse(open(argv[2], "rb").read())
        for f in lib.get("functions", [lib]):
            if f["name"] == argv[3]: print(translate(f["bitcode"])[0]); return 0
        print("no such function", file=sys.stderr); return 1
    runtime_tiles = len(argv) == 4 and argv[1] == "--runtime-implicit-tile-imageblock"
    src, out = argv[2:4] if runtime_tiles else argv[1:3]
    data = Path(src).read_bytes()
    cache = os.environ.get("INIX_AIR_CACHE", "")
    if cache:    # 4.INIX-648: a library translated once is reused, so a run of many processes on mlx's 18 MB binary.metal translates it once
        key = cache_key(data, implicit_tile_imageblock=runtime_tiles); hit = os.path.join(cache, key)
        if not os.path.exists(os.path.join(hit, "library.txt")):
            os.makedirs(cache, exist_ok=True)
            tmp = tempfile.mkdtemp(prefix=key + ".", dir=cache)
            translate_lib(data, tmp, implicit_tile_imageblock=runtime_tiles)
            try: os.rename(tmp, hit)
            except OSError: subprocess.run(["rm", "-rf", tmp])     # another process got there first
        if os.path.exists(out): os.rmdir(out)
        os.symlink(hit, out)
        print(Path(hit, "library.txt").read_text(), end="")
        return 0
    os.makedirs(out, exist_ok=True)
    print("\n".join(translate_lib(data, out, implicit_tile_imageblock=runtime_tiles)))
    return 0


def cache_key(data, *, implicit_tile_imageblock=False):
    """Hash the library, the translator sources, the translation mode and the output settings."""
    import hashlib
    h = hashlib.sha256(data)
    h.update(bytes([implicit_tile_imageblock]))
    for p in (__file__, llparse.__file__, os.path.join(HERE, "..", "appletools", "metal.py")):
        h.update(Path(p).read_bytes())
    for k in sorted(os.environ):
        if k.startswith("INIX_AIR_") and k not in ("INIX_AIR_CACHE", "INIX_AIR_JOBS"): h.update(f"{k}={os.environ[k]}\n".encode())
    return h.hexdigest()


def translate_one(args, *, stitch_graphs=None, stitch_libraries=(), strict=False, implicit_tile_imageblock=False, visible_functions=(), linked_visible=()):
    """library.txt lines of one function; SPIR-V goes to out/<name>.spv."""
    name, bitcode, out = args
    try:
        text, refl, varyings, stage, tx = translate(bitcode, stitch_graphs=stitch_graphs, stitch_libraries=stitch_libraries,
                                                   implicit_tile_imageblock=implicit_tile_imageblock, visible_functions=visible_functions,
                                                   linked_visible=linked_visible)
        spv = os.path.join(out, name + ".spv")
        assemble(text, spv)
        with open(spv, "rb") as fh: data = fh.read()
        varying_words = location_words(data, varyings)
        variants = colour_variant_files(tx, name, out, varying_words) if tx.mixed_colour else []
        lines = [f"function {name} {stage} {name}.spv"] + ["  " + x for x in refl + varying_words + variants + option_words(data, tx.rt_options)]
        lines += ["  " + a for a in getattr(tx, "argbuf_lines", [])] + ["  " + line for line in argbuf_layouts(tx)]
        if stage == "vertex" and tx.patch: lines += ["  " + x for x in tess_stage_files(tx, name, out)]
        return lines + ["  " + x for x in meta_lines(tx.m)]
    except (Unsupported, llparse.ParseError) as e:
        if strict:
            raise
        try: meta = meta_lines(llparse.parse(headers_only(disasm(bitcode))))
        except Exception: meta = []
        return [f"function {name} unsupported -", "  reason " + str(e).replace("\n", " | ")[:500]] + ["  " + x for x in meta]


def colour_variant_files(tx, name, out, varying_words):
    (index, lane, shift, mask), field = tx.mixed_colour
    lines = [f"rtfclane {index} {lane} {shift} {mask}", "rtselect " + " ".join(map(str, field))]
    for integer in (0, 1):
        for loc in range(8):
            if loc & mask != loc or (integer, loc) == (0, 0):
                continue
            variant = Tx(tx.m, tx.fname, colour_variant=(integer, loc))
            variant.visible_tables = tx.visible_tables
            variant.guard_visible_refs = tx.guard_visible_refs
            if variant.guard_visible_refs: variant.refl.append("linked_visible")
            text, refl, varyings = variant.run()
            filename = f"{name}.rt.{integer}.{loc}.spv"
            path = Path(out, filename)
            assemble(text, path)
            if refl != tx.refl or location_words(path.read_bytes(), varyings) != varying_words:
                raise Unsupported("mixed colour output changes fragment input reflection")
            lines.append(f"rtvariant {integer} {loc} {filename}")
    return lines


def headers_only(text):
    """10.INIX-715: the module with every function body dropped (its define becomes a declare), for meta_lines of a function whose body cannot be parsed."""
    out, body = [], False
    for ln in text.splitlines():
        if body:
            if ln.startswith("}"): body = False
            continue
        if ln.startswith("define ") and ln.rstrip().endswith("{"):
            out.append("declare " + ln[len("define "):].rstrip()[:-1].rstrip()); body = True
        else: out.append(ln)
    return "\n".join(out) + "\n"


def meta_lines(m):
    """10.INIX-715: what a function declares, also for one that cannot be translated, for MTLFunction's functionConstantsDictionary and vertexAttributes:
    "fconst INDEX TYPE NAME" per entry of air.function_constants and "vattr LOCATION TYPE NAME" per [[stage_in]] or [[attribute]] vertex input."""
    out = []
    for ref in m.named_md.get("air.function_constants", []):
        n = m.md[ref]
        try: out.append(f"fconst {int(n[3][1])} {str(n[1][1]).replace(' ', '') or '-'} {str(n[2][1]).replace(' ', '') or '-'}")
        except (IndexError, TypeError, ValueError): pass
    # the entry's buffer, texture and sampler arguments, as the translator reflects them, for a function it cannot translate (softmtl uses these then):
    # "marg KIND SLOT SIZE ACCESS TYPE NAME" (KIND as inixmtl.h IM_ARG_*: 0 buffer, 2 texture, 3 sampler) and "mmem ..." as bufmember
    for key in STAGES:
        for ref in m.named_md.get(key, []):
            node = m.md[ref]
            if not node or len(node) < 3: continue
            for a in md_list(m, node[2]):
                a = md_list(m, a)
                if len(a) > 2 and a[1] == ("str", "air.function_constant"): a = [a[0]] + a[3:]
                if len(a) < 2: continue
                d, tags = md_kv(a[1:])
                tag = tags[0] if tags else ""
                li = d.get("air.location_index")
                if not li or li[0] != "int": continue
                slot = li[1]
                nm = str(d.get("air.arg_name", ("str", "-"))[1]).replace(" ", "") or "-"
                tn = str(d.get("air.arg_type_name", ("str", "-"))[1]).replace(" ", "") or "-"
                if tag == "air.buffer" and d.get("air.address_space", ("int", 1))[1] != 3:
                    acc = "read_write" if "air.read_write" in tags else "write" if "air.write" in tags else "read"
                    out.append(f"marg 0 {slot} {d.get('air.buffer_size', d.get('air.arg_type_size', ('int', 0)))[1]} {acc} {tn} {nm}")
                    if "air.struct_type_info" in d:
                        try: out.extend("m" + x[3:] for x in struct_members(m, slot, d["air.struct_type_info"]))   # bufmember -> mmember
                        except Exception: pass
                elif tag == "air.texture":
                    acc = "write" if "air.write" in tags else "read_write" if "air.read_write" in tags else "sample" if "air.sample" in tags else "read"
                    out.append(f"marg 2 {slot} 0 {acc} {tn} {nm}")
                elif tag == "air.sampler":
                    out.append(f"marg 3 {slot} 0 read {tn} {nm}")
    for key in ("air.vertex",):
        for ref in m.named_md.get(key, []):
            node = m.md[ref]
            if not node or len(node) < 3: continue
            for a in md_list(m, node[2]):
                a = md_list(m, a)
                if ("str", "air.vertex_input") not in a: continue
                d, _ = md_kv(a[1:])
                if "air.location_index" not in d: continue
                out.append(f"vattr {d['air.location_index'][1]} {str(d.get('air.arg_type_name', ('str', '-'))[1]).replace(' ', '') or '-'} "
                           f"{str(d.get('air.arg_name', ('str', '-'))[1]).replace(' ', '') or '-'}")
    return out


def translate_lib(data, out, *, implicit_tile_imageblock=False):
    """Translate every function of a metallib into out; INIX_AIR_JOBS > 1 translates that many functions at once (the output is the same, in library order)."""
    import metal
    lib = metal.parse(data)
    work = [(f["name"], f["bitcode"], out) for f in lib.get("functions", [lib])]
    translate_entry = partial(translate_one, implicit_tile_imageblock=implicit_tile_imageblock)
    jobs = int(os.environ.get("INIX_AIR_JOBS", "1") or 1)
    parts = [None] * len(work)

    def run(some):
        order = sorted(some, key=lambda i: len(work[i][1]), reverse=True)
        if jobs > 1 and len(order) > 1:
            import multiprocessing
            with multiprocessing.get_context("fork").Pool(jobs) as pool:
                done = pool.map(translate_entry, [work[i] for i in order], chunksize=1)
        else: done = [translate_entry(work[i]) for i in order]
        for i, part in zip(order, done): parts[i] = part

    # mo-4zvmmv: functions can share one module (CoreImage's ci_filters: 615 functions, one module of 0.6 MB). A refusal is about the module, so one of them speaks for all.
    first = {}
    for i, (_, bitcode, _) in enumerate(work): first.setdefault(bitcode, i)
    run(first.values())
    for i, (name, bitcode, _) in enumerate(work):
        lead = first[bitcode]
        if parts[i] is None and parts[lead][0] == f"function {work[lead][0]} unsupported -": parts[i] = [f"function {name} unsupported -"] + parts[lead][1:]
    run([i for i, part in enumerate(parts) if part is None])
    lines = [x for p in parts for x in p]
    with open(os.path.join(out, "library.txt"), "w") as fh: fh.write("\n".join(lines) + "\n")
    return lines


def tess_stage_files(tx, name, out):
    """The vertex and control shaders a post-tessellation vertex function needs under Vulkan (Metal has neither), as files next to it, and their reflection lines."""
    locs = getattr(tx, "cp_locs", []) if getattr(tx, "cp_vars", None) is not None else []
    members = getattr(tx, "cp_types", []) if locs else []
    try:
        for suffix, text in (("tessvert", tess_vertex_shader(members, locs)), ("tessctrl", tess_control_shader(members, locs, tx.patch))):
            assemble(text, os.path.join(out, f"{name}.{suffix}.spv"))
    except Unsupported as e:
        return ["tessreason " + str(e).replace("\n", " | ")[:400]]
    return [f"tessvert {name}.tessvert.spv", f"tessctrl {name}.tessctrl.spv"]


def struct_members(m, slot, sti_ref, depth=0, out=None):
    """10.INIX-715: "bufmember SLOT DEPTH OFFSET SIZE WORD TYPE NAME" per member of a buffer argument's struct, depth first, for the MTLStructType of the
    pipeline reflection. air.struct_type_info lists offset, size, a word, type name and name per member; a struct member's own list comes before it
    (as "air.struct_type_info", list)."""
    out = [] if out is None else out
    sti = md_list(m, sti_ref); j = 0
    while j < len(sti) and depth < 8:
        nested = None
        while j < len(sti) and sti[j][0] != "int":   # tagged values before a member: a nested struct's list
            if sti[j][0] == "str" and j + 1 < len(sti):
                if sti[j][1] == "air.struct_type_info": nested = sti[j + 1]
                j += 2
            else:
                if sti[j][0] in ("ref", "tuple") and nested is None: nested = sti[j]
                j += 1
        if j + 4 >= len(sti): break
        off, sz, word, tname, fname = sti[j][1], sti[j + 1][1], sti[j + 2][1], sti[j + 3][1], sti[j + 4][1]; j += 5
        if not isinstance(off, int) or not isinstance(sz, int): break
        out.append(f"bufmember {slot} {depth} {off} {sz} {word if isinstance(word, int) else 0} {str(tname).replace(' ', '') or '-'} {str(fname).replace(' ', '') or '-'}")
        if nested is not None: struct_members(m, slot, nested, depth + 1, out)
    return out


def argbuf_members(m, sti_ref, base_id=0, base_offset=0):
    """Yield the ID, byte offset and kind of each argument buffer member."""
    sti = md_list(m, sti_ref)
    j = 0
    while j < len(sti):
        # AIR can put type metadata before the five fields of a member.
        attributes = {}
        while j + 1 < len(sti) and sti[j][0] == "str":
            attributes[sti[j][1]] = sti[j + 1]
            j += 2
        if j + 4 >= len(sti) or sti[j][0] != "int":
            raise Unsupported("invalid argument buffer member metadata")
        offset = base_offset + sti[j][1]
        j += 5
        if j >= len(sti) or sti[j] != ("str", "air.indirect_argument"):
            continue
        if j + 1 >= len(sti):
            raise Unsupported("missing indirect argument metadata")
        arg_ref = sti[j + 1]
        j += 2
        if arg_ref[0] == "int" and "air.struct_type_info" in attributes:
            # An inline struct uses an integer base ID and member IDs relative to it.
            yield from argbuf_members(m, attributes["air.struct_type_info"], base_id + arg_ref[1], offset)
        else:
            arg = md_list(m, arg_ref)
            ad, atags = md_kv(arg[1:])
            kind = {"air.buffer": "buffer", "air.texture": "texture", "air.sampler": "sampler"}.get(atags[0], atags[0])
            yield base_id + ad["air.location_index"][1], offset, kind


def argbuf_layouts(tx):
    """Write the argument buffer layout for MTLArgumentEncoder."""
    out = []
    for tag, d, _, _ in tx.arg_info.values():
        if tag != "air.indirect_buffer":
            continue
        slot = d["air.location_index"][1]
        size = d.get("air.buffer_size", d.get("air.arg_type_size"))[1]
        out.append(f"argbuf {slot} {size}")
        for arg_id, offset, kind in argbuf_members(tx.m, d["air.struct_type_info"]):
            out.append(f"argid {slot} {arg_id} {offset} {kind}")
    return out


if __name__ == "__main__":
    sys.exit(main(sys.argv))
