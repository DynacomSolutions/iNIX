#!/usr/bin/env python3 -I
"""Offline deterministic Linux parity self-test for mo-2hvp3y:
  - ui_reality_render: offscreen render checksum parity (unlit & PBR RealityKit/Metal shaders,
    AIR -> SPIR-V determinism, Mac render710 oracle checksums, and .rkassets -> .reality packing)
  - metal_shaders: native MSL -> .air -> default.metallib compilation across target platforms
  - metal_cache: content-addressed shader cache hit/miss/invalidation, metal-xctoolchain-cache.sh,
    and metal-wine toolchain.verified_cache key-poison rejection
  - coreml_mlmodelc: CoreML spec v1 neuralNetwork & spec v7 ML Program compilation and determinism

Run:
  python3 -I scripts/reality/selftest_metal_coreml_reality_parity.py [-v]

Standard library plus repository modules only; no network or private binary oracles required.
"""
from __future__ import annotations

import base64
import concurrent.futures
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "scripts", "appletools"))
sys.path.insert(0, os.path.join(REPO, "scripts", "metal-linux"))
sys.path.insert(0, os.path.join(REPO, "scripts", "metal-wine"))

import zipfile  # noqa: E402
import air2spv  # noqa: E402
import bitcode  # noqa: E402
import compile_reality  # noqa: E402
import coreml  # noqa: E402
import llparse  # noqa: E402
import metal  # noqa: E402
import msl  # noqa: E402
import mslparse  # noqa: E402
import offscreen_render  # noqa: E402
import pipeline_assert  # noqa: E402
import reality710  # noqa: E402
import toolchain as mw_toolchain  # noqa: E402


def _load_metal_standin():
    path = os.path.join(REPO, "scripts", "swiftbuild", "standins", "metal.py")
    spec = importlib.util.spec_from_file_location("inix_metal_standin", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


metal_standin = _load_metal_standin()

SPIRV_TOOLS = bool(shutil.which("spirv-as") and shutil.which("spirv-val"))
W = offscreen_render.DEFAULT_WIDTH
H = offscreen_render.DEFAULT_HEIGHT
BG_BGRA = offscreen_render.DEFAULT_BG_BGRA


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def _has_opaque_pointers(bc: bytes) -> bool:
    mod = bitcode._find(bitcode.parse(bc), bitcode.MODULE)[0]
    return any(
        isinstance(r, bitcode.Rec) and r.vals[0] == 25
        for t in bitcode._find(mod.items, bitcode.TYPE)
        for r in t.items
    )


# Minimal protobuf wire encoder for synthesizing CoreML fixtures offline.
def _pb_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _pb_len(field: int, payload: bytes) -> bytes:
    return _pb_varint((field << 3) | 2) + _pb_varint(len(payload)) + payload


def _pb_uint(field: int, val: int) -> bytes:
    return _pb_varint((field << 3) | 0) + _pb_varint(val)


def _pb_feature(name: str, shape: list[int], dtype: int) -> bytes:
    packed_shape = b"".join(_pb_varint(d) for d in shape)
    ma = _pb_len(1, packed_shape) + _pb_uint(2, dtype)
    ftype = _pb_len(5, ma)
    return _pb_len(1, name.encode("utf-8")) + _pb_len(3, ftype)


def _pb_float_list(vals: list[float]) -> bytes:
    return _pb_len(1, b"".join(struct.pack("<f", v) for v in vals))


def _synth_nn_mlmodel(
    n_in: int,
    n_out: int,
    weights: list[float],
    bias: list[float] | None = None,
    hidden: tuple[int, list[float], list[float] | None] | None = None,
) -> bytes:
    desc = _pb_len(1, _pb_feature("x", [n_in], coreml.DOUBLE)) + _pb_len(10, _pb_feature("y", [n_out], coreml.DOUBLE))
    layers = bytearray()
    if hidden is None:
        ip = _pb_uint(1, n_in) + _pb_uint(2, n_out) + _pb_len(20, _pb_float_list(weights))
        if bias is not None:
            ip += _pb_uint(10, 1) + _pb_len(21, _pb_float_list(bias))
        layers += _pb_len(1, _pb_len(1, b"fc0") + _pb_len(2, b"x") + _pb_len(3, b"y") + _pb_len(140, ip))
    else:
        n_hid, hw, hb = hidden
        ip0 = _pb_uint(1, n_in) + _pb_uint(2, n_hid) + _pb_len(20, _pb_float_list(hw))
        if hb is not None:
            ip0 += _pb_uint(10, 1) + _pb_len(21, _pb_float_list(hb))
        layers += _pb_len(1, _pb_len(1, b"fc0") + _pb_len(2, b"x") + _pb_len(3, b"t0") + _pb_len(140, ip0))
        relu_act = _pb_len(10, b"")
        layers += _pb_len(1, _pb_len(1, b"relu0") + _pb_len(2, b"t0") + _pb_len(3, b"r0") + _pb_len(130, relu_act))
        ip1 = _pb_uint(1, n_hid) + _pb_uint(2, n_out) + _pb_len(20, _pb_float_list(weights))
        if bias is not None:
            ip1 += _pb_uint(10, 1) + _pb_len(21, _pb_float_list(bias))
        layers += _pb_len(1, _pb_len(1, b"fc1") + _pb_len(2, b"r0") + _pb_len(3, b"y") + _pb_len(140, ip1))
    return _pb_uint(1, 1) + _pb_len(2, desc) + _pb_len(500, bytes(layers))


def _pb_mil_tensor_type(dims: list[int], dtype: int = coreml.FP32) -> bytes:
    dim_msgs = b"".join(_pb_len(3, _pb_len(1, _pb_uint(1, d))) for d in dims)
    tt = _pb_uint(1, dtype) + _pb_uint(2, len(dims)) + dim_msgs
    return _pb_len(1, tt)


def _pb_mil_string_attr(name: str, val: str) -> bytes:
    sval = _pb_len(4, _pb_len(1, val.encode("utf-8")))
    imm = _pb_len(1, sval)
    v = _pb_len(3, imm)
    return _pb_len(1, name.encode("utf-8")) + _pb_len(2, v)


def _pb_mil_arg(param_name: str, binding_name: str) -> bytes:
    b = _pb_len(1, binding_name.encode("utf-8"))
    arg = _pb_len(1, b)
    return _pb_len(1, param_name.encode("utf-8")) + _pb_len(2, arg)


def _pb_mil_op(kind: str, out_name: str, out_dims: list[int], args: list[tuple[str, str]], attrs: bytes, dtype: int = coreml.FP32) -> bytes:
    op = _pb_len(1, kind.encode("utf-8"))
    for k, v in args:
        op += _pb_len(2, _pb_mil_arg(k, v))
    op += _pb_len(3, _pb_len(1, out_name.encode("utf-8")) + _pb_len(2, _pb_mil_tensor_type(out_dims, dtype)))
    op += attrs
    return op


def _synth_mlprogram_package(root: str, dtype: int = coreml.FP32, bad_op: str | None = None) -> tuple[str, bytes]:
    pkg = os.path.join(root, "SynthProg.mlpackage")
    wdir = os.path.join(pkg, "Data", "com.apple.CoreML", "weights")
    os.makedirs(wdir, exist_ok=True)
    # 2x4 fp32 weights + 2 fp32 bias
    raw_w = b"".join(struct.pack("<f", v) for v in [0.5, -0.25, 1.0, 0.0, 0.25, 0.75, -0.5, 1.5])
    raw_b = b"".join(struct.pack("<f", v) for v in [0.1, -0.1])
    weight_bytes = struct.pack("<II", 2, 2).ljust(64, b"\0")
    for raw in (raw_w, raw_b):
        pos = len(weight_bytes)
        weight_bytes += struct.pack("<IIQQQ", 0xDEADBEEF, 2, len(raw), pos + 64, 0).ljust(64, b"\0")
        weight_bytes += raw + bytes(-len(raw) % 64)
    with open(os.path.join(wdir, "weight.bin"), "wb") as f:
        f.write(weight_bytes)

    blob_w = _pb_len(5, _pb_len(1, b"@model_path/weights/weight.bin") + _pb_uint(2, 64))
    blob_b = _pb_len(5, _pb_len(1, b"@model_path/weights/weight.bin") + _pb_uint(2, 192))
    ops = [
        _pb_mil_op(
            "const",
            "fc_weight",
            [2, 4],
            [],
            _pb_len(5, _pb_mil_string_attr("name", "fc_weight")) + _pb_len(5, _pb_len(1, b"val") + _pb_len(2, blob_w)),
            dtype=dtype,
        ),
        _pb_mil_op(
            "const",
            "fc_bias",
            [2],
            [],
            _pb_len(5, _pb_mil_string_attr("name", "fc_bias")) + _pb_len(5, _pb_len(1, b"val") + _pb_len(2, blob_b)),
            dtype=dtype,
        ),
        _pb_mil_op(
            bad_op or "linear",
            "fc",
            [1, 2],
            [("x", "x"), ("weight", "fc_weight"), ("bias", "fc_bias")],
            _pb_len(5, _pb_mil_string_attr("name", "fc")),
            dtype=dtype,
        ),
        _pb_mil_op(
            "relu",
            "out",
            [1, 2],
            [("x", "fc")],
            _pb_len(5, _pb_mil_string_attr("name", "out")),
            dtype=dtype,
        ),
    ]
    blk = _pb_len(2, b"out") + b"".join(_pb_len(3, op) for op in ops)
    fn_in = _pb_len(1, b"x") + _pb_len(2, _pb_mil_tensor_type([1, 4], dtype))
    fn = _pb_len(1, fn_in) + _pb_len(2, b"CoreML6") + _pb_len(3, _pb_len(1, b"CoreML6") + _pb_len(2, blk))
    prog = _pb_uint(1, 1) + _pb_len(2, _pb_len(1, b"main") + _pb_len(2, fn))
    ft_desc = coreml.FLOAT32_ARRAY if dtype == coreml.FP32 else coreml.DOUBLE
    desc = _pb_len(1, _pb_feature("x", [1, 4], ft_desc)) + _pb_len(10, _pb_feature("out", [1, 2], ft_desc))
    spec = _pb_uint(1, 7) + _pb_len(2, desc) + _pb_len(502, prog)
    with open(os.path.join(pkg, "Data", "com.apple.CoreML", "model.mlmodel"), "wb") as f:
        f.write(spec)
    return pkg, weight_bytes


FS_UNLIT_IR = """target triple = "air64_v26-apple-macosx14.0.0"
%struct.FragmentGeometry = type { <4 x float> }
define %struct.FragmentGeometry @_ZN2re22createFragmentGeometryI9VertexOutEENS_16FragmentGeometryET_Dv3_f(float %0, float %1, float %2, float %3, float %4, float %5, float %6, float %7, float %8, float %9, float %10, float %11, float %12, float %13, float %14) {
  %r = insertvalue %struct.FragmentGeometry undef, <4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>, 0
  ret %struct.FragmentGeometry %r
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

FS_REALITY_PBR_IR = """target triple = "air64_v26-apple-macosx14.0.0"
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


class RealityRenderParity(unittest.TestCase):
    """ui_reality_render: offscreen render checksums, shader translation determinism, and .reality packing."""

    def test_offscreen_unlit_and_pbr_render_checksums_deterministic(self) -> None:
        unlit_box_sha256 = "ce97fcb747530431a1afbef4738df11bd27d034d4ba3153ac964e044945663e7"
        unlit_box_fnv1a64 = "d78c25f1ed751905"
        unlit_box_nonbg = 784
        pbr_sphere_base_rgb = (0.78, 0.36, 0.22)
        pbr_sphere_sha256 = "e08fe06255f0cc2c17c50ed9b9ba2f957aa62c14e1a20bc73befde7e2a6346df"
        pbr_sphere_fnv1a64 = "1b36b9d90cff0f99"
        pbr_sphere_nonbg = 616

        def px(buf: bytes, x: int, y: int) -> tuple[int, int, int, int]:
            i = (y * W + x) * 4
            return (buf[i], buf[i + 1], buf[i + 2], buf[i + 3])

        box1 = offscreen_render.render_unlit_box()
        box2 = offscreen_render.render_unlit_box()
        self.assertEqual(box1, box2)
        box_info = offscreen_render.verify_render_checksum(
            box1,
            expected_sha256=unlit_box_sha256,
            expected_fnv1a64=unlit_box_fnv1a64,
        )
        # Geometry and BGRA channel order invariants for unlit box [18, 46) x [18, 46).
        self.assertEqual(box_info["bytes"], W * H * 4)
        self.assertEqual(box_info["nonbg"], unlit_box_nonbg)
        self.assertEqual(px(box1, 0, 0), BG_BGRA)
        self.assertEqual(px(box1, 32, 32), (38, 64, 217, 255))

        pbr1 = offscreen_render.render_pbr_sphere(base_rgb=pbr_sphere_base_rgb)
        pbr2 = offscreen_render.render_pbr_sphere(base_rgb=pbr_sphere_base_rgb)
        self.assertEqual(pbr1, pbr2)
        pbr_info = offscreen_render.verify_render_checksum(
            pbr1,
            expected_sha256=pbr_sphere_sha256,
            expected_fnv1a64=pbr_sphere_fnv1a64,
        )
        self.assertEqual(pbr_info["bytes"], W * H * 4)
        self.assertEqual(pbr_info["nonbg"], pbr_sphere_nonbg)

        # Symmetry invariant: sphere covers both left/right and top/bottom halves equally.
        bg = bytes(BG_BGRA)
        left_px = sum(1 for y in range(H) for x in range(32) if pbr1[(y * W + x) * 4 : (y * W + x) * 4 + 4] != bg)
        right_px = sum(1 for y in range(H) for x in range(32, W) if pbr1[(y * W + x) * 4 : (y * W + x) * 4 + 4] != bg)
        top_px = sum(1 for y in range(32) for x in range(W) if pbr1[(y * W + x) * 4 : (y * W + x) * 4 + 4] != bg)
        bot_px = sum(1 for y in range(32, H) for x in range(W) if pbr1[(y * W + x) * 4 : (y * W + x) * 4 + 4] != bg)
        self.assertEqual(left_px, right_px)
        self.assertEqual(top_px, bot_px)

        # Lighting invariant: lit upper-right octant is strictly brighter than shadowed lower-left.
        lit_luma = sum(px(pbr1, 37, 25)[:3])
        dark_luma = sum(px(pbr1, 25, 37)[:3])
        self.assertGreater(lit_luma, dark_luma)

        rep_a = offscreen_render.encode_r710("box", box1) + offscreen_render.encode_r710("scene", pbr1)
        rep_b = offscreen_render.encode_r710("box", box2) + offscreen_render.encode_r710("scene", pbr2)
        self.assertEqual([r[0] for r in reality710.compare(rep_a, rep_b, tol=0)], ["EQ", "EQ"])

        # Negative mutation 1: removing directional/specular lighting fails verification and diffs.
        pbr_flat = offscreen_render.render_pbr_sphere(
            base_rgb=pbr_sphere_base_rgb, diffuse_strength=0.0, specular_strength=0.0
        )
        self.assertNotEqual(offscreen_render.sha256_hex(pbr1), offscreen_render.sha256_hex(pbr_flat))
        with self.assertRaises(ValueError):
            offscreen_render.verify_render_checksum(pbr_flat, expected_sha256=pbr_sphere_sha256)
        rep_flat = offscreen_render.encode_r710("box", box1) + offscreen_render.encode_r710("scene", pbr_flat)
        self.assertEqual([r[0] for r in reality710.compare(rep_flat, rep_a, tol=0)], ["EQ", "DIFF"])

        # Negative mutation 2: swapping B/R channels or dropping G fails pinned digest verification.
        box_swapped = bytearray(box1)
        for i in range(0, len(box_swapped), 4):
            box_swapped[i], box_swapped[i + 2] = box_swapped[i + 2], box_swapped[i]
        self.assertNotEqual(px(bytes(box_swapped), 32, 32), (38, 64, 217, 255))
        with self.assertRaises(ValueError):
            offscreen_render.verify_render_checksum(bytes(box_swapped), expected_sha256=unlit_box_sha256)
        rep_swap = offscreen_render.encode_r710("box", bytes(box_swapped)) + offscreen_render.encode_r710("scene", pbr1)
        self.assertEqual([r[0] for r in reality710.compare(rep_swap, rep_a, tol=0)], ["DIFF", "EQ"])

        pbr_swapped = bytearray(pbr1)
        for i in range(0, len(pbr_swapped), 4):
            pbr_swapped[i], pbr_swapped[i + 2] = pbr_swapped[i + 2], pbr_swapped[i]
        with self.assertRaises(ValueError):
            offscreen_render.verify_render_checksum(bytes(pbr_swapped), expected_sha256=pbr_sphere_sha256)

        pbr_no_green = bytearray(pbr1)
        for i in range(0, len(pbr_no_green), 4):
            pbr_no_green[i + 1] = 0
        with self.assertRaises(ValueError):
            offscreen_render.verify_render_checksum(bytes(pbr_no_green), expected_sha256=pbr_sphere_sha256)

        # Negative mutation 3: missing half the sphere / altered radius changes nonbg and fails verification.
        pbr_half = bytearray(pbr1)
        for y in range(H):
            for x in range(32):
                i = (y * W + x) * 4
                pbr_half[i : i + 4] = bg
        self.assertLess(offscreen_render.count_nonbg(bytes(pbr_half)), pbr_sphere_nonbg)
        with self.assertRaises(ValueError):
            offscreen_render.verify_render_checksum(bytes(pbr_half), expected_sha256=pbr_sphere_sha256)
        pbr_small = offscreen_render.render_pbr_sphere(base_rgb=pbr_sphere_base_rgb, radius=8.0)
        self.assertLess(offscreen_render.count_nonbg(pbr_small), pbr_sphere_nonbg)
        rep_geom = offscreen_render.encode_r710("box", box1) + offscreen_render.encode_r710("scene", pbr_small)
        self.assertEqual([r[0] for r in reality710.compare(rep_geom, rep_a, tol=0)], ["EQ", "DIFF"])

        # Changing shader material parameters changes checksum deterministically.
        box_alt = offscreen_render.render_unlit_box(tint_rgba=(0.20, 0.70, 0.30, 1.0))
        pbr_alt = offscreen_render.render_pbr_sphere(base_rgb=(0.14, 0.58, 0.62))
        rep_alt = offscreen_render.encode_r710("box", box_alt) + offscreen_render.encode_r710("scene", pbr_alt)
        self.assertEqual([r[0] for r in reality710.compare(rep_alt, rep_a, tol=0)], ["DIFF", "DIFF"])

    def test_mac_render710_oracle_checksums_stable(self) -> None:
        art = os.path.join(REPO, "docs", "research", "artifacts", "inix-710")
        mac26 = _read_text(os.path.join(art, "mac-render710-xcode26.txt"))
        mac27 = _read_text(os.path.join(art, "mac-render710-xcode27.txt"))
        self.assertEqual([r[0] for r in reality710.compare(mac26, mac27, tol=0)], ["EQ", "EQ"])
        cases, _ = reality710.parse(mac27)
        for name, want_meta_part in (
            ("box", "fnv=398ebe40f9a241f7 nonbg=805"),
            ("scene", "fnv=6467b584acba3f2d nonbg=60"),
        ):
            px = reality710.pixels(cases[name])
            self.assertIsNotNone(px)
            self.assertEqual(len(px), W * H * 4)
            self.assertIn(want_meta_part, cases[name]["meta"])

        # Negative: single-channel 1-LSB flip is caught at tol=0.
        mut = bytearray(reality710.pixels(cases["box"]))
        mut[0] ^= 1
        mut_rep = offscreen_render.encode_r710("box", bytes(mut)) + offscreen_render.encode_r710(
            "scene", reality710.pixels(cases["scene"])
        )
        self.assertEqual([r[0] for r in reality710.compare(mut_rep, mac27, tol=0)], ["DIFF", "EQ"])

    def test_fs_unlit_and_fs_reality_pbr_spirv_deterministic(self) -> None:
        def translate_unlit() -> tuple[str, list[str]]:
            m = llparse.parse(FS_UNLIT_IR)
            air2spv.inline_calls(m, "fsUnlit")
            text, refl, _ = air2spv.Tx(m, "fsUnlit").run()
            return text, refl

        def translate_pbr() -> tuple[str, list[str]]:
            tx = air2spv.Tx(llparse.parse(FS_REALITY_PBR_IR), "fsRealityPbr")
            tx.csmp_state = {"pbr_csmp": (34901797601017929, 0)}
            text, refl, _ = tx.run()
            return text, refl

        u1, ur1 = translate_unlit()
        u2, _ = translate_unlit()
        self.assertEqual(_sha256(u1.encode("utf-8")), _sha256(u2.encode("utf-8")))
        self.assertIn("SubgroupLocalInvocationId", u1)
        self.assertTrue(any("uniformsMaterial" in r for r in ur1))

        p1, pr1 = translate_pbr()
        p2, _ = translate_pbr()
        self.assertEqual(_sha256(p1.encode("utf-8")), _sha256(p2.encode("utf-8")))
        self.assertIn("gentag 2", pr1)
        self.assertIn(f"OpConstant %u64 {air2spv.SMPX_TAG}", p1)

        if SPIRV_TOOLS:
            with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
                for name, src in (("fsUnlit", u1), ("fsRealityPbr", p1)):
                    out = os.path.join(td, f"{name}.spv")
                    air2spv.assemble(src, out)
                    self.assertGreater(os.path.getsize(out), 0)

    def test_rkassets_with_shader_packs_deterministically(self) -> None:
        shader_src = _read_text(os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal"))
        _, mlib = msl.compile_library_native(shader_src, platform="xros", src="Shader.metal", driver=("default.metallib", None))
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            bundle = os.path.join(td, "Parity.rkassets")
            os.makedirs(bundle)
            with open(os.path.join(bundle, "Scene.usda"), "w", encoding="utf-8") as f:
                f.write('#usda 1.0\ndef Xform "Root" {}\n')
            with open(os.path.join(bundle, "Shader.metal"), "w", encoding="utf-8") as f:
                f.write(shader_src)
            with open(os.path.join(bundle, "default.metallib"), "wb") as f:
                f.write(mlib)
            out1 = os.path.join(td, "a.reality")
            out2 = os.path.join(td, "b.reality")
            s1 = compile_reality.compile_rkassets(bundle, out1, platform="visionOS")
            s2 = compile_reality.compile_rkassets(bundle, out2, platform="visionOS")
            self.assertEqual(s1["sha256"], s2["sha256"])
            self.assertEqual(_read_bytes(out1), _read_bytes(out2))
            problems = compile_reality.check_reality(out1)
            self.assertEqual(problems, [], problems)
            with zipfile.ZipFile(out1) as zf:
                names = set(zf.namelist())
                self.assertIn("assets/Scene.usdz", names)
                self.assertIn("assets/default.metallib", names)
                amap = json.loads(zf.read("assetMap.json").decode("utf-8"))
                self.assertEqual(amap["raw:default.metallib"]["typeName"], "Shader")


class MetalShaderParity(unittest.TestCase):
    """metal_shaders: native MSL -> .air -> default.metallib compilation across target platforms."""

    def test_shader_compiles_deterministically_across_platforms(self) -> None:
        src = _read_text(os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal"))
        targets = (
            ("macosx", "macosx", "26.0"),
            ("iphoneos", "ios", "26.0"),
            ("iphonesimulator", "ios-simulator", "26.0"),
            ("appletvos", "tvos", "26.0"),
            ("xros", "xros", "26.0"),
        )
        seen_hashes: set[str] = set()
        for plat, pa_os, ver in targets:
            with self.subTest(platform=plat):
                air1, lib1 = msl.compile_library_native(src, platform=plat, src="Shader.metal", driver=("default.metallib", None))
                air2, lib2 = msl.compile_library_native(src, platform=plat, src="Shader.metal", driver=("default.metallib", None))
                self.assertEqual(_sha256(air1), _sha256(air2))
                self.assertEqual(_sha256(lib1), _sha256(lib2))
                seen_hashes.add(_sha256(lib1))

                parsed = metal.parse(lib1)
                self.assertTrue(parsed["hash_ok"])
                self.assertTrue(parsed["size_ok"])
                self.assertEqual(parsed["os_version"], 26)
                self.assertFalse(_has_opaque_pointers(parsed["bitcode"]))

                fn_type = {0: "vertex", 1: "fragment", 2: "kernel"}.get(parsed["type"], str(parsed["type"]))
                checks = pipeline_assert.check(lib1, pa_os, ver, [(parsed["name"], fn_type)])
                self.assertTrue(all(checks.values()), checks)

        # Every platform target produces a distinct metallib.
        self.assertEqual(len(seen_hashes), len(targets))

    def test_negative_corrupt_truncated_and_unsupported_msl_rejected(self) -> None:
        src = _read_text(os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal"))
        _, lib = msl.compile_library_native(src, platform="macosx", src="Shader.metal", driver=("default.metallib", None))
        fn_info = metal.parse(lib)
        fn_type = {0: "vertex", 1: "fragment", 2: "kernel"}.get(fn_info["type"], str(fn_info["type"]))
        fn = [(fn_info["name"], fn_type)]
        self.assertFalse(all(pipeline_assert.check(lib[:-5], "macosx", "26.0", fn).values()))
        flipped = bytearray(lib)
        bc = fn_info["bitcode"]
        bc_off = lib.index(bc)
        flipped[bc_off + len(bc) // 2] ^= 1
        self.assertFalse(all(pipeline_assert.check(bytes(flipped), "macosx", "26.0", fn).values()))
        with self.assertRaises((msl.Unsupported, mslparse.ParseError)):
            msl.compile_library_native("kernel void bad() { __asm(\"nop\"); }", platform="macosx", src="bad.metal")


class MetalShaderCacheParity(unittest.TestCase):
    """metal_cache: content-addressed shader cache reuse, toolchain cache script, and key-poison checks."""

    def test_shipped_metal_standin_shader_cache_hit_miss_and_invalidation(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        src = _read_text(shader_path)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            cache_dir = os.path.join(td, "cache")
            # 1. Cold miss -> populates shipped cache directory.
            k1, hit1, (a1, l1) = metal_standin.compile_source_cached(
                src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=cache_dir
            )
            self.assertFalse(hit1)
            self.assertTrue(os.path.isfile(os.path.join(cache_dir, k1, "manifest.json")))

            # 2. Warm hit -> returns identical bytes without invoking msl compiler.
            with mock.patch.object(metal_standin.msl, "compile_library_native", side_effect=AssertionError("should hit cache")):
                k2, hit2, (a2, l2) = metal_standin.compile_source_cached(
                    src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=cache_dir
                )
            self.assertTrue(hit2)
            self.assertEqual(k1, k2)
            self.assertEqual((a1, l1), (a2, l2))

            # 3. Platform, OS version, flag, and source changes all produce distinct keys and miss.
            k_plat, hit_plat, (_, l_plat) = metal_standin.compile_source_cached(
                src, "iphoneos27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=cache_dir
            )
            self.assertFalse(hit_plat)
            self.assertNotEqual(k1, k_plat)
            self.assertNotEqual(l1, l_plat)

            k_ver, hit_ver, _ = metal_standin.compile_source_cached(
                src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="27.0", cache_dir=cache_dir
            )
            self.assertFalse(hit_ver)
            self.assertNotEqual(k1, k_ver)

            k_flag, hit_flag, _ = metal_standin.compile_source_cached(
                src,
                "macosx27",
                "Shader.metal",
                driver_name="default.metallib",
                osver="26.0",
                flags=["-ffast-math"],
                cache_dir=cache_dir,
            )
            self.assertFalse(hit_flag)
            self.assertNotEqual(k1, k_flag)

            k_src, hit_src, _ = metal_standin.compile_source_cached(
                src + "\n// change\n",
                "macosx27",
                "Shader.metal",
                driver_name="default.metallib",
                osver="26.0",
                cache_dir=cache_dir,
            )
            self.assertFalse(hit_src)
            self.assertNotEqual(k1, k_src)

            # 4. Tampering cached metallib invalidates entry and forces clean rebuild.
            lib_path = os.path.join(cache_dir, k1, "default.metallib")
            with open(lib_path, "ab") as f:
                f.write(b"\xff")
            k_rebuilt, hit_rebuilt, (a_rebuilt, l_rebuilt) = metal_standin.compile_source_cached(
                src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=cache_dir
            )
            self.assertFalse(hit_rebuilt)
            self.assertEqual(k1, k_rebuilt)
            self.assertEqual((a1, l1), (a_rebuilt, l_rebuilt))

            # 4b. Non-dict manifest.json (e.g. `[]`) and missing manifest.json heal cleanly.
            manifest_path = os.path.join(cache_dir, k1, "manifest.json")
            with open(manifest_path, "w", encoding="utf-8") as f:
                f.write("[]")
            k_list, hit_list, (a_list, l_list) = metal_standin.compile_source_cached(
                src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=cache_dir
            )
            self.assertFalse(hit_list)
            self.assertEqual(k1, k_list)
            self.assertEqual((a1, l1), (a_list, l_list))

            os.remove(manifest_path)
            k_miss, hit_miss, (a_miss, l_miss) = metal_standin.compile_source_cached(
                src, "macosx27", "Shader.metal", driver_name="default.metallib", osver="26.0", cache_dir=cache_dir
            )
            self.assertFalse(hit_miss)
            self.assertEqual(k1, k_miss)
            self.assertEqual((a1, l1), (a_miss, l_miss))
            self.assertTrue(os.path.isfile(manifest_path))

            # 5. CLI entrypoint respects INIX_METAL_SHADER_CACHE end-to-end.
            cli_cache = os.path.join(td, "cli-cache")
            out_lib = os.path.join(td, "default.metallib")
            with mock.patch.dict(os.environ, {metal_standin.SHADER_CACHE_ENV: cli_cache}):
                self.assertEqual(metal_standin.main("metal", ["-mmacosx-version-min=26.0", shader_path, "-o", out_lib]), 0)
                first_lib = _read_bytes(out_lib)
                with mock.patch.object(
                    metal_standin.msl, "compile_library_native", side_effect=AssertionError("CLI should hit cache")
                ):
                    self.assertEqual(
                        metal_standin.main("metal", ["-mmacosx-version-min=26.0", shader_path, "-o", out_lib]), 0
                    )
                self.assertEqual(_read_bytes(out_lib), first_lib)

    def test_shader_cache_key_includes_all_compiler_modules(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        src = _read_text(shader_path)
        standin_path = os.path.realpath(os.path.join(REPO, "scripts", "swiftbuild", "standins", "metal.py"))
        appletools_dir = os.path.realpath(os.path.join(REPO, "scripts", "appletools"))

        # Verify in a clean subprocess that EVERY module loaded from scripts/appletools/
        # (and the stand-in itself) during a native compile is covered by CACHE_COMPILER_MODULES.
        probe = (
            "import importlib.util, json, os, sys\n"
            "standin, shader, appletools = sys.argv[1], sys.argv[2], sys.argv[3]\n"
            "spec = importlib.util.spec_from_file_location('inix_metal_standin', standin)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "sys.modules['inix_metal_standin'] = mod\n"
            "spec.loader.exec_module(mod)\n"
            "src = open(shader, encoding='utf-8').read()\n"
            "mod.compile_source_cached(src, 'macosx27', 'Shader.metal', driver_name='default.metallib', osver='26.0')\n"
            "mod.compile_source_cached(src, 'macosx27', 'Shader.metal', compile_only=True, osver='26.0')\n"
            "loaded = sorted({\n"
            "    os.path.realpath(m.__file__)\n"
            "    for m in list(sys.modules.values())\n"
            "    if getattr(m, '__file__', None) and (\n"
            "        os.path.realpath(m.__file__).startswith(appletools + os.sep)\n"
            "        or os.path.realpath(m.__file__) == standin\n"
            "    )\n"
            "})\n"
            "print(json.dumps(loaded))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-I", "-c", probe, standin_path, shader_path, appletools_dir],
            capture_output=True,
            text=True,
            check=True,
        )
        loaded_paths = set(json.loads(proc.stdout))
        covered_paths = {os.path.realpath(p) for _, p in metal_standin.CACHE_COMPILER_MODULES}
        self.assertTrue(
            loaded_paths.issubset(covered_paths),
            f"missing compiler modules in CACHE_COMPILER_MODULES: {sorted(loaded_paths - covered_paths)}",
        )
        expected_modules = {"standin_metal", "metal", "msl", "mslparse", "reflect", "bcw", "llir", "bitcode", "airv29"}
        actual_modules = {name for name, _ in metal_standin.CACHE_COMPILER_MODULES}
        self.assertTrue(expected_modules.issubset(actual_modules), actual_modules)

        base_key = metal_standin.shader_cache_key(
            src, "macosx27", "26.0", src_name="Shader.metal", driver_name="default.metallib"
        )
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            for name, path in metal_standin.CACHE_COMPILER_MODULES:
                with self.subTest(module=name):
                    mut_path = os.path.join(td, f"{name}.py")
                    with open(mut_path, "wb") as out:
                        out.write(_read_bytes(path) + b"\n# cache-key-mutation\n")
                    patched = tuple((n, mut_path if n == name else p) for n, p in metal_standin.CACHE_COMPILER_MODULES)
                    with mock.patch.object(metal_standin, "CACHE_COMPILER_MODULES", patched):
                        mut_key = metal_standin.shader_cache_key(
                            src, "macosx27", "26.0", src_name="Shader.metal", driver_name="default.metallib"
                        )
                    self.assertNotEqual(base_key, mut_key, name)

    def test_shader_cache_key_includes_src_name_compile_only(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        src = _read_text(shader_path)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            src_a = os.path.join(td, "A.metal")
            src_b = os.path.join(td, "B.metal")
            with open(src_a, "w", encoding="utf-8") as f:
                f.write(src)
            with open(src_b, "w", encoding="utf-8") as f:
                f.write(src)
            cache_dir = os.path.join(td, "cache")
            air_a = os.path.join(td, "A.air")
            air_b = os.path.join(td, "B.air")
            air_b_uncached = os.path.join(td, "B_uncached.air")
            with mock.patch.dict(os.environ, {metal_standin.SHADER_CACHE_ENV: cache_dir}):
                self.assertEqual(metal_standin.main("metal", ["-c", "-mmacosx-version-min=26.0", src_a, "-o", air_a]), 0)
                self.assertEqual(metal_standin.main("metal", ["-c", "-mmacosx-version-min=26.0", src_b, "-o", air_b]), 0)
            with mock.patch.dict(os.environ, {metal_standin.SHADER_CACHE_ENV: ""}):
                self.assertEqual(
                    metal_standin.main("metal", ["-c", "-mmacosx-version-min=26.0", src_b, "-o", air_b_uncached]), 0
                )
            bytes_b = _read_bytes(air_b)
            bytes_b_uncached = _read_bytes(air_b_uncached)
            self.assertEqual(bytes_b, bytes_b_uncached)
            self.assertIn(b"B.metal", bytes_b)
            self.assertNotIn(b"A.metal", bytes_b)

    def test_shader_cache_concurrent_compiles(self) -> None:
        standin = os.path.join(REPO, "scripts", "swiftbuild", "standins", "metal.py")
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        workers = 10
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            cache_dir = os.path.join(td, "shared-cache")

            def run_one(idx: int) -> tuple[int, str, bytes]:
                wdir = os.path.join(td, f"w{idx}")
                os.makedirs(wdir, exist_ok=True)
                out = os.path.join(wdir, "default.metallib")
                env = dict(os.environ)
                env[metal_standin.SHADER_CACHE_ENV] = cache_dir
                proc = subprocess.run(
                    [sys.executable, "-I", standin, "-mmacosx-version-min=26.0", shader_path, "-o", out],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                data = _read_bytes(out) if proc.returncode == 0 else b""
                return proc.returncode, proc.stderr, data

            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                results = list(ex.map(run_one, range(workers)))
            for idx, (rc, err, _) in enumerate(results):
                self.assertEqual(rc, 0, f"worker {idx} failed: {err}")
            first = results[0][2]
            self.assertGreater(len(first), 0)
            for idx, (_, _, data) in enumerate(results[1:], start=1):
                self.assertEqual(data, first, f"worker {idx} produced different metallib")

    def test_shader_cache_unusable_path_falls_back_cleanly(self) -> None:
        shader_path = os.path.join(REPO, "examples", "appletools-fixtures", "Shader.metal")
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            ref_dir = os.path.join(td, "ref")
            os.makedirs(ref_dir)
            ref_lib = os.path.join(ref_dir, "default.metallib")
            with mock.patch.dict(os.environ, {metal_standin.SHADER_CACHE_ENV: ""}):
                self.assertEqual(metal_standin.main("metal", ["-mmacosx-version-min=26.0", shader_path, "-o", ref_lib]), 0)
            ref_bytes = _read_bytes(ref_lib)

            # 1. Cache path points to an existing regular file instead of a directory.
            not_a_dir = os.path.join(td, "not-a-dir")
            with open(not_a_dir, "w", encoding="utf-8") as f:
                f.write("block")
            file_dir = os.path.join(td, "from-file-cache")
            os.makedirs(file_dir)
            out_file = os.path.join(file_dir, "default.metallib")
            with mock.patch.dict(os.environ, {metal_standin.SHADER_CACHE_ENV: not_a_dir}):
                self.assertEqual(
                    metal_standin.main("metal", ["-mmacosx-version-min=26.0", shader_path, "-o", out_file]), 0
                )
            self.assertEqual(_read_bytes(out_file), ref_bytes)

            # 2. Cache path points to a read-only directory (skip permission check when root).
            if os.geteuid() != 0:
                ro_dir = os.path.join(td, "ro-cache")
                os.makedirs(ro_dir)
                os.chmod(ro_dir, 0o555)
                try:
                    ro_out_dir = os.path.join(td, "from-ro-cache")
                    os.makedirs(ro_out_dir)
                    out_ro = os.path.join(ro_out_dir, "default.metallib")
                    with mock.patch.dict(os.environ, {metal_standin.SHADER_CACHE_ENV: ro_dir}):
                        self.assertEqual(
                            metal_standin.main("metal", ["-mmacosx-version-min=26.0", shader_path, "-o", out_ro]), 0
                        )
                    self.assertEqual(_read_bytes(out_ro), ref_bytes)
                finally:
                    os.chmod(ro_dir, 0o755)

    def test_metal_xctoolchain_cache_script_selftest(self) -> None:
        script = os.path.join(REPO, "scripts", "ci", "metal-xctoolchain-cache.sh")
        proc = subprocess.run(["bash", script, "--self-test"], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_metal_wine_verified_cache_rejects_poisoned_keys(self) -> None:
        pinned = next(iter(mw_toolchain.PINNED))
        alien = "0" * 64
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            alien_dir = os.path.join(td, alien)
            os.makedirs(alien_dir)
            with open(os.path.join(alien_dir, "ok.json"), "w", encoding="utf-8") as f:
                json.dump({"sha256": alien}, f)
            with self.assertRaises(mw_toolchain.ToolError):
                mw_toolchain.verified_cache({"INIX_METAL_CACHE": td})

            pinned_dir = os.path.join(td, pinned)
            os.makedirs(pinned_dir)
            with open(os.path.join(pinned_dir, "ok.json"), "w", encoding="utf-8") as f:
                json.dump({"sha256": alien}, f)
            with self.assertRaises(mw_toolchain.ToolError):
                mw_toolchain.verified_cache({"INIX_METAL_CACHE": td})

            with open(os.path.join(pinned_dir, "ok.json"), "w", encoding="utf-8") as f:
                json.dump({"sha256": pinned}, f)
            self.assertEqual(mw_toolchain.verified_cache({"INIX_METAL_CACHE": td}), pinned)


class CoreMLParity(unittest.TestCase):
    """coreml_mlmodelc: deterministic neuralNetwork & ML Program compilation and negative rejection."""

    def test_tiny_mlmodel_matches_oracle_metadata_and_analytics_hashes(self) -> None:
        src_path = os.path.join(REPO, "examples", "appletools-fixtures", "Tiny.mlmodel")
        src = _read_bytes(src_path)
        f1 = coreml.compile_model(src, "Tiny")
        f2 = coreml.compile_model(src, "Tiny")
        self.assertEqual(len(f1), 8)
        self.assertEqual(sorted(f1), sorted(f2))
        for rel in f1:
            self.assertEqual(_sha256(f1[rel]), _sha256(f2[rel]), rel)

        ora_meta = _read_bytes(
            os.path.join(REPO, "docs", "research", "artifacts", "inix-021", "oracle", "Tiny.mlmodelc", "metadata.json")
        )
        self.assertEqual(f1["metadata.json"], ora_meta)

        an = f1["analytics/coremldata.bin"]
        for rel in ("model.espresso.net", "model.espresso.shape", "model.espresso.weights"):
            digest = base64.b64encode(hashlib.sha256(f1[rel]).digest())
            self.assertIn(digest, an, rel)
        self.assertIn(base64.b64encode(hashlib.sha256(src).digest()), an)

        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(coreml.main(["coreml.py", src_path, td]), 0)
            out_dir = os.path.join(td, "Tiny.mlmodelc")
            for rel, data in f1.items():
                self.assertEqual(_read_bytes(os.path.join(out_dir, rel)), data, rel)

    def test_synthesized_neural_networks_bias_nobias_and_fused_relu(self) -> None:
        w = [0.25, -0.5, 0.75, 1.0]
        b = [0.1, -0.2]
        m_bias = _synth_nn_mlmodel(2, 2, w, bias=b)
        m_bias_alt = _synth_nn_mlmodel(2, 2, [0.5, -0.5, 0.75, 1.0], bias=b)
        m_nobias = _synth_nn_mlmodel(2, 2, w, bias=None)
        m_deep = _synth_nn_mlmodel(2, 2, [1.0, 0.0, 0.0, 1.0, 0.5, -0.5], bias=b, hidden=(3, [0.1] * 6, [0.2] * 3))

        c_bias = coreml.compile_model(m_bias, "Bias")
        c_bias_alt = coreml.compile_model(m_bias_alt, "Bias")
        c_nobias = coreml.compile_model(m_nobias, "NoBias")
        c_deep = coreml.compile_model(m_deep, "Deep")

        # Weight edit changes weights & hash while keeping net/shape identical.
        self.assertEqual(c_bias["model.espresso.net"], c_bias_alt["model.espresso.net"])
        self.assertEqual(c_bias["model.espresso.shape"], c_bias_alt["model.espresso.shape"])
        self.assertNotEqual(c_bias["model.espresso.weights"], c_bias_alt["model.espresso.weights"])
        self.assertNotEqual(c_bias["analytics/coremldata.bin"], c_bias_alt["analytics/coremldata.bin"])

        # Bias toggle changes espresso net layer schema.
        self.assertNotEqual(c_bias["model.espresso.net"], c_nobias["model.espresso.net"])

        # ReLU fuses into inner_product layer in espresso net.
        deep_net = json.loads(c_deep["model.espresso.net"].decode("utf-8"))
        self.assertEqual(len(deep_net["layers"]), 2)
        self.assertEqual(deep_net["layers"][0]["has_relu"], 1)
        self.assertEqual(deep_net["layers"][1]["has_relu"], 0)

    def test_synthesized_mlprogram_package_compiles_deterministically(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            pkg, weights = _synth_mlprogram_package(td)
            f1 = coreml.compile_package(pkg, "SynthProg")
            f2 = coreml.compile_package(pkg, "SynthProg")
            self.assertEqual(sorted(f1), sorted(f2))
            for rel in f1:
                self.assertEqual(_sha256(f1[rel]), _sha256(f2[rel]), rel)
            self.assertEqual(f1["weights/weight.bin"], weights)
            mil = f1["model.mil"].decode("utf-8")
            self.assertIn("program(1.0)", mil)
            self.assertIn("linear(", mil)
            self.assertIn("relu(", mil)
            meta = json.loads(f1["metadata.json"].decode("utf-8"))
            self.assertEqual(meta[0]["modelType"]["name"], "MLModelType_mlProgram")

    def test_negative_unsupported_coreml_inputs_rejected(self) -> None:
        with self.assertRaises(coreml.Unsupported):
            coreml.compile_model(_pb_uint(1, 99), "BadVer")
        with self.assertRaises(coreml.Unsupported):
            coreml.compile_model(b"\x0b", "BadWire")  # wire type 3 (start group)
        with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as td:
            pkg_bad_dtype, _ = _synth_mlprogram_package(os.path.join(td, "d"), dtype=coreml.DOUBLE)
            with self.assertRaises(coreml.Unsupported):
                coreml.compile_package(pkg_bad_dtype, "BadDtype")
            pkg_bad_op, _ = _synth_mlprogram_package(os.path.join(td, "o"), bad_op="conv")
            with self.assertRaises(coreml.Unsupported):
                coreml.compile_package(pkg_bad_op, "BadOp")


if __name__ == "__main__":
    unittest.main()
