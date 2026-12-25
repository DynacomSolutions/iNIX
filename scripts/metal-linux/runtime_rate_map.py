#!/usr/bin/env python3
"""Run the synthetic rate-map AIR fixture on Lavapipe in bounds modes 0 and 2."""
import ctypes as C
import os
from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "appletools"))
import metal

FORWARD = "air.map_screen_to_physical_coordinates.v2f32.p2i8.i32"
INVERSE = "air.map_physical_to_screen_coordinates.v2f32.p2i8.i32"

KERNEL = f"""target triple = "air64_v26-apple-macosx14.0.0"
declare <2 x float> @{FORWARD}(<2 x float>, ptr addrspace(2), i32)
declare <2 x float> @{INVERSE}(<2 x float>, ptr addrspace(2), i32)

define void @k(ptr addrspace(1) %data, ptr addrspace(2) %map, i32 %tid) {{
  %t = zext i32 %tid to i64
  %row = getelementptr [5 x i32], ptr addrspace(1) %data, i64 %t
  %lp = getelementptr i32, ptr addrspace(1) %row, i64 4
  %layer = load i32, ptr addrspace(1) %lp, align 4
  %xy = load <2 x float>, ptr addrspace(1) %row, align 4
  %pp = getelementptr i32, ptr addrspace(1) %row, i64 2
  %physical = load <2 x float>, ptr addrspace(1) %pp, align 4
  %mapped = call <2 x float> @{FORWARD}(<2 x float> %xy, ptr addrspace(2) %map, i32 %layer)
  %screen = call <2 x float> @{INVERSE}(<2 x float> %physical, ptr addrspace(2) %map, i32 %layer)
  store <2 x float> %mapped, ptr addrspace(1) %row, align 4
  store <2 x float> %screen, ptr addrspace(1) %pp, align 4
  ret void
}}
!air.kernel = !{{!0}}
!0 = !{{ptr @k, !1, !2}}
!1 = !{{}}
!2 = !{{!3, !4, !5}}
!3 = !{{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_name", !"uint", !"air.arg_name", !"data"}}
!4 = !{{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_name", !"metal::rasterization_rate_map_data", !"air.arg_name", !"map"}}
!5 = !{{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"tid"}}
"""

# Layer 0 horizontal edges are 0, 1, 2, 2.75, 3.25.
# Its vertical edges are 0, 0.5, 1.25, 2.25, 3.25.
# Layer 1 uses constant horizontal rate 1 and constant vertical rate 0.5.
CASES = (
    ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
    ((1, 1, 1, 0.5, 0), (1, 0.5, 1, 1, 0)),
    ((2.5, 1.5, 2.375, 0.875, 0), (2.375, 0.875, 2.5, 1.5, 0)),
    ((3.5, 3.5, 3, 2.75, 0), (3, 2.75, 3.5, 3.5, 0)),
    ((4, 4, 3.25, 3.25, 0), (3.25, 3.25, 4, 4, 0)),
    ((-1, float("inf"), float("inf"), -1, 0), (0, 3.25, 4, 0, 0)),
    ((float("nan"), 1, 1, float("nan"), 0), (0, 0.5, 1, 0, 0)),
    ((2.5, 3.5, 2.5, 1.75, 1), (2.5, 1.75, 2.5, 3.5, 1)),
    ((4, 3, 2, 1, 2), (0, 0, 0, 0, 2)),
    ((4, 3, 2, 1, 0xffffffff), (0, 0, 0, 0, 0xffffffff)),
)


def run(library):
    runtime = C.CDLL(str(Path(library).resolve()))
    p, size, i, u32, u64 = C.c_void_p, C.c_size_t, C.c_int, C.c_uint32, C.c_uint64
    signatures = {
        "device_create": (p, p, size),
        "device_name": (C.c_char_p, p),
        "device_bounds": (u64, p),
        "library_create": (p, p, p, size, p, size),
        "library_release": (None, p),
        "function_create": (p, p, C.c_char_p, p, i, p, size),
        "function_release": (None, p),
        "compute_create": (p, p, p, p, size),
        "compute_release": (None, p),
        "buffer_create": (p, p, size, p),
        "buffer_address": (u64, p),
        "buffer_contents": (p, p),
        "buffer_release": (None, p),
        "rate_map_create": (p, u32, u32, u32, C.POINTER(u32), C.POINTER(C.c_float), size),
        "rate_map_release": (None, p),
        "rate_map_parameter_size": (size, p),
        "rate_map_parameter_alignment": (size,),
        "rate_map_copy_parameters": (i, p, p, size),
        "rate_map_physical_size": (i, p, u32, C.POINTER(u32), C.POINTER(u32)),
        "rate_map_coordinates": (i, p, u32, i, C.POINTER(C.c_float), C.POINTER(C.c_float)),
        "cmd_create": (p, p),
        "cmd_release": (None, p),
        "cmd_set_compute": (None, p, p),
        "cmd_set_buffer": (None, p, i, i, u64),
        "cmd_set_safety": (None, p, u64, u64),
        "cmd_dispatch": (i, p, u32, u32, u32, u32, u32, u32, i),
        "cmd_commit": (i, p),
        "cmd_error": (C.c_char_p, p),
    }
    api = {}
    for name, (result, *args) in signatures.items():
        fn = getattr(runtime, "im_" + name)
        fn.restype, fn.argtypes = result, args
        api[name] = fn

    error = C.create_string_buffer(1024)
    err = (error, len(error))
    mode = os.environ["INIX_MTL_BOUNDS"]
    device = api["device_create"](*err)
    assert device, error.value
    device_name = api["device_name"](device).decode()
    assert "llvmpipe" in device_name.lower(), device_name
    assert bool(api["device_bounds"](device)) == (mode == "2")

    bitcode = metal.llvm("llvm-as", KERNEL.encode())
    mtl = metal.pack_multi([dict(name="k", type=2, bitcode=bitcode)])
    lib = api["library_create"](device, mtl, len(mtl), *err)
    assert lib, error.value
    fn = api["function_create"](lib, b"k", None, 0, *err)
    assert fn, error.value
    pipeline = api["compute_create"](device, fn, *err)
    assert pipeline, error.value

    counts = (u32 * 4)(5, 5, 1, 1)
    samples = (C.c_float * 12)(1, 1, 0.75, 0.5, 0.25, 0.25, 0.5, 0.75, 1, 1, 1, 0.5)
    create = api["rate_map_create"]
    assert not create(0, 4, 2, counts, samples, len(samples))
    assert not create(4, 4, 3, counts, samples, len(samples))
    assert not create(4, 4, 2, counts, samples, len(samples) - 1)
    assert not create(4, 4, 2, (u32 * 4)(0, 2, 1, 1), samples, len(samples))
    assert not create(4, 4, 2, counts, (C.c_float * 12)(float("nan")), len(samples))
    assert not create(4, 4, 2, counts, (C.c_float * 12)(1.5), len(samples))
    rate_map = create(4, 4, 2, counts, samples, len(samples))
    assert rate_map
    samples[0] = 0
    width, height = u32(), u32()
    for layer, expected in enumerate(((4, 4), (4, 2))):
        assert api["rate_map_physical_size"](rate_map, layer, C.byref(width), C.byref(height)) == 0
        assert (width.value, height.value) == expected
    for coords, expected in CASES:
        for inverse in (0, 1):
            j = 2 * inverse
            x, y = map(C.c_float, coords[j:j + 2])
            rc = api["rate_map_coordinates"](rate_map, coords[4], inverse, C.byref(x), C.byref(y))
            if coords[4] < 2:
                assert rc == 0 and (x.value, y.value) == expected[j:j + 2], (coords, inverse)
            else:
                assert rc == -1

    length = api["rate_map_parameter_size"](rate_map)
    offset = 2 * api["rate_map_parameter_alignment"]()
    params = api["buffer_create"](device, offset + length, bytes([0xff]) * (offset + length))
    assert params
    copy = api["rate_map_copy_parameters"]
    assert copy(rate_map, params, 1) == -1
    assert copy(rate_map, params, offset * 2) == -1
    assert copy(rate_map, params, offset) == 0
    assert C.string_at(api["buffer_contents"](params), offset) == bytes([0xff]) * offset
    api["rate_map_release"](rate_map)

    def dispatch(parameter_offset, expected):
        inputs = b"".join(struct.pack("<4fI", *row) for row, _ in CASES)
        out = api["buffer_create"](device, len(inputs), inputs)
        flags = api["buffer_create"](device, 8, bytes(8))
        cmd = api["cmd_create"](device)
        assert out and flags and cmd
        api["cmd_set_compute"](cmd, pipeline)
        api["cmd_set_buffer"](cmd, 2, 0, api["buffer_address"](out))
        api["cmd_set_buffer"](cmd, 2, 1, api["buffer_address"](params) + parameter_offset)
        api["cmd_set_safety"](cmd, api["buffer_address"](flags), 0)
        assert api["cmd_dispatch"](cmd, len(CASES), 1, 1, 1, 1, 1, 1) == 0, api["cmd_error"](cmd)
        assert api["cmd_commit"](cmd) == 0, api["cmd_error"](cmd)
        assert C.string_at(api["buffer_contents"](flags), 8) == bytes(8)
        actual = C.string_at(api["buffer_contents"](out), len(inputs))
        assert list(struct.iter_unpack("<4fI", actual)) == expected, list(struct.iter_unpack("<4fI", actual))
        api["cmd_release"](cmd)
        api["buffer_release"](flags)
        api["buffer_release"](out)

    dispatch(offset, [expected for _, expected in CASES])
    dispatch(0, [(0, 0, 0, 0, row[4]) for row, _ in CASES])
    api["buffer_release"](params)
    api["compute_release"](pipeline)
    api["function_release"](fn)
    api["library_release"](lib)
    print(f"{device_name}: bounds {mode}, {len(CASES)} exact coordinate pairs in both directions")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        run(sys.argv[1])
    else:
        for mode in ("0", "2"):
            env = dict(os.environ, INIX_MTL_BOUNDS=mode, INIX_AIR_BOUNDS=mode)
            env.pop("INIX_AIR_RATE_MAP", None)
            subprocess.run([sys.executable, "-I", __file__, sys.argv[1], "--run"], env=env, check=True)
