#!/usr/bin/env python3
"""Exercise the softmtl client against mtlhost and a legacy FIFO peer."""
import ctypes as C
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import tempfile
from threading import Thread
import time

MW_HELLO, MW_LIB, MW_FN, MW_RPIPE, MW_NEWBUF, MW_NEWTEX, MW_RUN, MW_RPIPE_BLEND = 1, 2, 3, 5, 6, 7, 10, 12
MW_NEWSAMP = 8
MW_FN_V2, MW_STITCH_LIB, MW_STITCH_FN = 13, 14, 15
MW_CPIPE, MW_FREE, MW_TILEPIPE = 4, 9, 16
MW_VISIBLE_FN, MW_VISIBLE_CAPS, MW_NEWTEX_SWIZZLE, MW_COMPOSITOR_CAPS = 17, 18, 19, 20
MR_VISIBLE_TABLE = 48
MR_SCISSOR, MR_RATE_MAP, MR_VIEWPORT, MR_RATE_MAP_LAYERS, MR_RENDER_LAYERS = 49, 50, 51, 52, 53
MR_TILE_TGMEM_LEN, MR_TILE_TGMEM = 54, 55
MW_FREE_STITCH_STAGE, MW_FREE_COMPUTE_PIPELINE = 3, 5
MR_TEX, MR_RBEGIN, MR_RPIPE, MR_DRAW, MR_REND, MR_VBUF, MR_RCOLOR = 2, 10, 11, 13, 15, 16, 18
MR_BUF, MR_CPIPE, MR_SETBUF, MR_BYTES, MR_SETTEX, MR_DISPATCH = 1, 3, 4, 5, 6, 9
MR_SETSAMP = 7
MR_TGMEM, MR_RESOLVE, MR_DISPATCHIND, MR_IMAGEBLOCK_SIZE = 8, 40, 41, 44
MR_TILE_SIZE, MR_TILEPIPE, MR_DISPATCH_TILE = 45, 46, 47
HEADER = struct.Struct("<IIQ")
REPLY = struct.Struct("<iIQ")
FN_INFO = struct.Struct("<2i")
FN_ARG = struct.Struct("<4i16s64s64s")
FN_MEMBER = struct.Struct("<6i48s64s")
Blend = C.c_int32 * 9
SecondaryBlend = Blend * 7


# Include both vertex tables to check the offset of the secondary blend records.
def pipeline(pipeline_id):
    return (struct.pack("<17I", pipeline_id, 1, 2, 70, 0, 1, 1, 0, 0, 0, 1, 0, 1, 0, 15, 1, 1)
            + struct.pack("<4I", 0, 103, 0, 0)
            + struct.pack("<4I", 0, 8, 0, 0))


def secondary(enabled=0, mask=15):
    blends = SecondaryBlend()
    blends[0][:] = (1, enabled, 0, 0, 1, 1, 1, 1, mask)
    return blends


def function(function_id, name, library_id=1, constants=(), alias=b""):
    entries = b"".join(struct.pack("<iI64s3I", -1 if isinstance(key, bytes) else key, first,
                                   key if isinstance(key, bytes) else b"", second, third, fourth)
                       for key, first, second, third, fourth in constants)
    return struct.pack("<4I", function_id, library_id, len(constants), len(alias)) + entries + name + alias


def argbuf(slot, ids, capacity, length=43 * 8):
    entries = len(ids)
    padding = [0] * (capacity - entries)
    offsets = [i * 8 for i in range(entries)] + padding
    kinds = [i % 3 for i in range(entries)] + padding
    return struct.pack(f"<{4 + 3 * capacity}i", slot, length, entries, 0,
                       *ids, *padding, *offsets, *kinds)


# Use an independent legacy layout with two records and a reflection tail.
LEGACY_ARGS = FN_INFO.pack(3, 2) + argbuf(16, range(32), 32) + argbuf(17, range(3), 32)
FN_TAIL = (struct.pack("<i", 1) + FN_ARG.pack(0, 16, 344, 0, b"read", b"struct", b"args")
           + struct.pack("<i", 1) + FN_MEMBER.pack(16, 0, 8, 8, 0, 0, b"float", b"m1"))


class Client:
    def __init__(self, path, fifo):
        os.environ["INIX_SOFTMTL_GPU"] = str(fifo)
        self.bridge = C.CDLL(str(path))
        result = [C.POINTER(C.c_void_p), C.POINTER(C.c_size_t)]
        self.bridge.smb_call.argtypes = [C.c_uint32, C.c_char_p, C.c_size_t, *result]
        self.bridge.smb_fn.argtypes = [C.c_char_p, C.c_size_t, *result]
        self.bridge.smb_rpipe.argtypes = [C.c_char_p, C.c_size_t, C.POINTER(Blend), *result]
        self.free = C.CDLL(None).free
        self.free.argtypes = [C.c_void_p]
        self.free.restype = None

    def request(self, function, args, expected):
        response, length = C.c_void_p(), C.c_size_t()
        status = function(*args, C.byref(response), C.byref(length))
        try:
            payload = C.string_at(response, length.value) if response else b""
        finally:
            self.free(response)
        assert status == expected, (status, expected, payload)
        return payload

    def call(self, op, payload, expected=0):
        return self.request(self.bridge.smb_call, (op, payload, len(payload)), expected)

    def fn(self, payload, expected=0):
        return self.request(self.bridge.smb_fn, (payload, len(payload)), expected)

    def rpipe(self, pipeline_id, blends, expected=0):
        payload = pipeline(pipeline_id)
        return self.request(self.bridge.smb_rpipe, (payload, len(payload), blends), expected)


def legacy_peer(fifo, requests):
    with (fifo / "req").open("rb") as req, (fifo / "resp").open("wb", buffering=0) as resp:
        for _ in range(8):
            op, _, size = HEADER.unpack(req.read(HEADER.size))
            body = req.read(size)
            requests.append((op, body))
            if op == MW_HELLO:
                status, answer = 0, b"legacy peer"
            elif op == MW_FN:
                status, answer = 0, LEGACY_ARGS + FN_TAIL
            elif op == MW_RPIPE:
                # The old host accepts the base payload and ignores any trailing bytes.
                status, answer = 0, b""
            else:
                status, answer = -1, f"unknown request {op}".encode()
            resp.write(REPLY.pack(status, 0, len(answer)) + answer)


def check_legacy(client, fifo):
    for name in ("req", "resp"):
        os.mkfifo(fifo / name)
    requests = []
    peer = Thread(target=legacy_peer, args=(fifo, requests), daemon=True)
    peer.start()
    client.rpipe(1, secondary())
    for pipeline_id, blends in ((2, secondary(mask=1)), (3, secondary(enabled=1))):
        assert client.rpipe(pipeline_id, blends, expected=-1) == b"unknown request 12"
    tile = struct.pack("<5I", 1, 1, 115, 1, 1)
    assert client.call(MW_TILEPIPE, tile, expected=-1) == b"unknown request 16"
    client.rpipe(4, SecondaryBlend())
    payload = function(1, b"argbuf43")
    expanded = FN_INFO.pack(3, 2) + argbuf(16, range(32), 64) + argbuf(17, range(3), 64)
    assert client.fn(payload) == expanded + FN_TAIL
    peer.join(timeout=5)
    assert not peer.is_alive()
    assert requests == [
        (MW_HELLO, b""),
        (MW_RPIPE, pipeline(1)),
        (MW_RPIPE_BLEND, pipeline(2) + bytes(secondary(mask=1))),
        (MW_RPIPE_BLEND, pipeline(3) + bytes(secondary(enabled=1))),
        (MW_TILEPIPE, tile),
        (MW_RPIPE, pipeline(4)),
        (MW_FN_V2, payload),
        (MW_FN, payload),
    ]
    print("Legacy peer preserves function reflection through MW_FN fallback.")
    print("Legacy peer accepts default secondary state and rejects custom masks and blending.")


def record(kind, data=b""):
    return HEADER.pack(kind, 0, len(data)) + data


def stitch_graph(name, nodes, output):
    return (struct.pack("<3I", len(name), len(nodes), output) + name
            + b"".join(struct.pack(f"<{2 + len(args)}I", fn, len(args), *args) for fn, args in nodes))


def check_draw(client, pipeline_id, red, green):
    texels = 8 * 8 * 4
    result = client.call(MW_RUN, b"".join([
        record(MR_TEX, struct.pack("<II", 1, 0) + bytes(texels)),
        record(MR_TEX, struct.pack("<II", 2, 0) + bytes(texels)),
        record(MR_RCOLOR, struct.pack("<4i4d", 1, 2, 2, 1, .125, .625, 0, 0)),
        record(MR_RBEGIN, struct.pack("<4i4d4id", 1, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)),
        record(MR_RPIPE, struct.pack("<I", pipeline_id)),
        record(MR_VBUF, struct.pack("<IIQ", 0, 1, 0)),
        record(MR_DRAW, struct.pack("<5I", 3, 0, 3, 1, 0)),
        record(MR_REND),
    ]))
    size = HEADER.size + 8 + texels
    assert len(result) == 2 * size, len(result)
    pixels = []
    for i in range(2):
        offset = i * size
        assert HEADER.unpack_from(result, offset) == (MR_TEX, 0, 8 + texels)
        assert struct.unpack_from("<II", result, offset + HEADER.size) == (i + 1, 0)
        pixels.append(result[offset + HEADER.size + 8:offset + size])
    drawn = 0
    for i, (r, g) in enumerate(struct.iter_unpack("<HH", pixels[1])):
        covered = pixels[0][4 * i] == 255
        expected = (red, green) if covered else (0x3000, 0x3900)
        assert (r, g) == expected, (i, covered, hex(r), hex(g))
        drawn += covered
    assert 0 < drawn < 64, drawn


def check_function_wire(client, library):
    client.call(MW_LIB, struct.pack("<I", 2) + library.read_bytes())
    legacy = client.call(MW_FN, function(3, b"argbuf43", library_id=2))
    v2 = client.call(MW_FN_V2, function(4, b"argbuf43", library_id=2))
    legacy_end, v2_end = FN_INFO.size + 400, FN_INFO.size + 784
    assert legacy[:legacy_end] == FN_INFO.pack(3, 1) + argbuf(16, range(32), 32)
    assert v2[:v2_end] == FN_INFO.pack(3, 1) + argbuf(16, range(43), 64)
    tail = v2[v2_end:]
    assert tail == legacy[legacy_end:]
    nargs, = struct.unpack_from("<i", tail)
    assert nargs == 1
    assert FN_ARG.unpack_from(tail, 4)[1:3] == (16, 344)
    member_count_at = 4 + nargs * FN_ARG.size
    members, = struct.unpack_from("<i", tail, member_count_at)
    assert members == 43
    assert len(tail) == member_count_at + 4 + members * FN_MEMBER.size
    assert client.fn(function(5, b"argbuf43", library_id=2)) == v2
    print("mtlhost returns 32 entries through MW_FN and all 43 through MW_FN_V2.")

    for index, (op, capacity) in enumerate(((MW_FN, 32), (MW_FN_V2, 64)), 6):
        reply = client.call(op, function(index, b"argbuf_sparse", library_id=2))
        expected = FN_INFO.pack(3, 1) + argbuf(16, (0, 4096), capacity, length=16)
        assert reply[:len(expected)] == expected, op
    print("mtlhost preserves sparse argument buffer ID 4096 in both wire layouts.")


def check_host(client, library):
    client.call(MW_LIB, struct.pack("<I", 1) + library.read_bytes())
    for i, name in enumerate((b"v", b"mrt"), 1):
        client.call(MW_FN, struct.pack("<4I", i, 1, 0, 0) + name)
    for i, fmt in ((1, 70), (2, 65)):
        client.call(MW_NEWTEX, struct.pack("<14I", i, fmt, 2, 8, 8, 1, 1, 5, 1, 1, 0, 0, 0, 0))
    client.call(MW_NEWBUF, struct.pack("<IIQ", 1, 0, 24))
    extended = pipeline(2) + bytes(secondary(enabled=1, mask=1))
    for op, payload in ((MW_RPIPE, extended), (MW_RPIPE_BLEND, extended[:-1])):
        assert b"table length" in client.call(op, payload, expected=-1)

    client.rpipe(1, secondary())
    check_draw(client, 1, 0x3400, 0x3A00)  # Default writes 0.25 and 0.75.
    client.rpipe(2, secondary(enabled=1, mask=1))
    check_draw(client, 2, 0x3600, 0x3900)  # Blend red to 0.375. Keep green at 0.625.
    print("mtlhost accepts both pipeline requests and returns the expected RG16Float pixels.")


def check_stitch(client):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from selftest import STITCH666_STAGE
    import metal

    # The graph adds a constant from one library and calls a second library to
    # combine it with the stage input. The stage stores (input + 7) * 3.
    helper = """define i32 @seven() {
  ret i32 7
}
!air.visible = !{!0}
!0 = !{ptr @seven}
"""
    combine = """define i32 @combine(i32 %a, i32 %b) {
  %sum = add i32 %a, %b
  %scaled = mul i32 %sum, 3
  ret i32 %scaled
}
!air.visible = !{!0}
!0 = !{ptr @combine}
"""
    for library, name, ir, kind in ((3, "k", STITCH666_STAGE, 2), (4, "seven", helper, 5),
                                    (5, "combine", combine, 5)):
        air = subprocess.run(["llvm-as", "-o", "-"], input=ir.encode(), capture_output=True, check=True).stdout
        client.call(MW_LIB, struct.pack("<I", library) + metal.pack(metal.wrap(air), name, ftype=kind))
        client.fn(function(library + 5, name.encode(), library_id=library))

    def descriptor(functions, *graphs):
        return struct.pack(f"<{3 + len(functions)}I", 6, len(functions), len(graphs), *functions) + b"".join(graphs)

    nodes = ((0, ()), (1, (0x80000000, 0)))
    good = stitch_graph(b"graph", nodes, 1)
    other = stitch_graph(b"other", ((0, ()),), 0)
    bad = (
        (descriptor((9, 999), good), b"missing function"),
        (descriptor((9, 10), good)[:-1], b"truncated"),
        (descriptor((9, 10), good) + b"extra", b"trailing"),
        (descriptor((9, 10), good, good), b"duplicate stitch graph"),
        (descriptor((9, 10), stitch_graph(b"graph", ((2, ()),), 0)), b"missing function index"),
        (descriptor((9, 10), stitch_graph(b"graph", ((1, (0x80000000, 0)),), 0)), b"invalid argument"),
        (descriptor((9, 10), stitch_graph(b"graph", ((0, (0x80000000,)),), 0)), b"arguments do not match"),
        (descriptor((9, 10), stitch_graph(b"graph", nodes, 2)), b"invalid output"),
        (descriptor((8, 10), good), b"requires a visible definition"),
    )
    for payload, error in bad:
        result = client.call(MW_STITCH_LIB, payload, expected=-1)
        assert error in result, (error, result)
        assert b"no library" in client.fn(function(11, b"graph", library_id=6), expected=-1)

    valid = descriptor((9, 10), good, other)
    assert client.call(MW_STITCH_LIB, valid) == b""
    assert b"occupied" in client.call(MW_STITCH_LIB, valid, expected=-1)
    assert client.fn(function(11, b"graph", library_id=6)) == FN_INFO.pack(5, 0) + bytes(8)
    client.fn(function(12, b"other", library_id=6))
    assert b"no function" in client.fn(function(13, b"missing", library_id=6), expected=-1)

    for ids, error in (((8, 999), b"missing linked function"), ((8, 9), b"requires a stitch graph"),
                       ((8, 12), b"requires a visible function declaration")):
        result = client.call(MW_STITCH_FN, struct.pack("<4I", 13, ids[0], 1, ids[1]), expected=-1)
        assert error in result, (error, result)
        assert b"no function" in client.call(MW_CPIPE, struct.pack("<2I", 3, 13), expected=-1)
    link = struct.pack("<4I", 13, 8, 1, 11)
    client.call(MW_STITCH_FN, link)
    # A kernel cannot be a vertex function. The rejected pipeline must release id 13.
    render = bytearray(pipeline(3))
    struct.pack_into("<I", render, 4, 13)
    assert b"another type" in client.call(MW_RPIPE, bytes(render), expected=-1)
    assert b"no function" in client.call(MW_CPIPE, struct.pack("<2I", 3, 13), expected=-1)
    client.call(MW_STITCH_FN, link)
    assert struct.unpack("<I", client.call(MW_CPIPE, struct.pack("<2I", 3, 13)))[0] > 0
    client.call(MW_NEWBUF, struct.pack("<IIQ", 2, 0, 4))
    run = b"".join((
        record(MR_BUF, struct.pack("<3I", 2, 0, 5)),
        record(MR_CPIPE, struct.pack("<I", 3)),
        record(MR_SETBUF, struct.pack("<4IQ", 2, 0, 2, 0, 0)),
        record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 1, 1, 1, 0)),
    ))
    assert client.call(MW_RUN, run) == record(MR_BUF, struct.pack("<3I", 2, 0, 36))
    # Leave one compiled stage pending alongside the live pipeline at disconnect.
    client.call(MW_STITCH_FN, struct.pack("<4I", 14, 8, 1, 11))
    print("mtlhost stitches two AIR libraries and dispatches the kernel (5 -> 36).")
    print("mtlhost rejects nine malformed descriptors and three invalid stage links without publishing an id.")


# The vertex table selects the left or right half of the target.
VISIBLE_TABLE_VERTEX = """
define { <4 x float> } @table_vertex(i32 %vertex, ptr addrspace(1) %table) {
  %function = call ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1) %table, i32 0)
  %result = call i32 %function(i32 5)
  %right = icmp eq i32 %result, 15
  %shift = uitofp i1 %right to float
  %tip = icmp eq i32 %vertex, 2
  %base_x = select i1 %tip, float 0.0, float -1.0
  %x = fadd float %base_x, %shift
  %top = icmp eq i32 %vertex, 1
  %base_y = select i1 %top, float 1.0, float -1.0
  %y = select i1 %tip, float 0.0, float %base_y
  %px = insertelement <4 x float> <float 0.0, float 0.0, float 0.0, float 1.0>, float %x, i32 0
  %position = insertelement <4 x float> %px, float %y, i32 1
  %out = insertvalue { <4 x float> } undef, <4 x float> %position, 0
  ret { <4 x float> } %out
}
declare ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1), i32)
!air.vertex = !{!0}
!0 = !{ptr @table_vertex, !1, !2}
!1 = !{!3}
!2 = !{!4, !5}
!3 = !{!"air.position", !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint"}
!5 = !{i32 1, !"air.visible_function_table", !"air.location_index", i32 1, i32 1, !"air.arg_name", !"table"}
"""

# The fragment table selects red or green independently of the vertex table.
VISIBLE_TABLE_FRAGMENT = """
define { <4 x float> } @table_fragment(ptr addrspace(1) %table) {
  %function = call ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1) %table, i32 0)
  %result = call i32 %function(i32 5)
  %red = icmp eq i32 %result, 15
  %color = select i1 %red, <4 x float> <float 1.0, float 0.0, float 0.0, float 1.0>,
                         <4 x float> <float 0.0, float 1.0, float 0.0, float 1.0>
  %out = insertvalue { <4 x float> } undef, <4 x float> %color, 0
  ret { <4 x float> } %out
}
declare ptr @air.get_function_pointer_visible_function_table(ptr addrspace(1), i32)
!air.fragment = !{!0}
!0 = !{ptr @table_fragment, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.visible_function_table", !"air.location_index", i32 1, i32 1, !"air.arg_name", !"table"}
"""


def visible_table_libraries(*, include_render=False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from selftest import VISIBLE_TABLE_STAGE, VISIBLE_TABLE_FUNCTIONS, visible_function_air
    import metal

    modules = [("table_kernel", VISIBLE_TABLE_STAGE, 2)]
    modules += [(name, visible_function_air(name), 5) for name in VISIBLE_TABLE_FUNCTIONS]
    if include_render:
        modules += [("table_vertex", VISIBLE_TABLE_VERTEX, 0), ("table_fragment", VISIBLE_TABLE_FRAGMENT, 1)]
    for name, ir, kind in modules:
        bc = metal.llvm("llvm-as", ir.encode())
        yield name, metal.pack(metal.wrap(bc), name, ftype=kind)


def check_visible_tables(client):
    assert struct.unpack("<I", client.call(MW_VISIBLE_CAPS, b""))[0] & 4
    for object_id, (name, library) in enumerate(visible_table_libraries(), 30):
        client.call(MW_LIB, struct.pack("<I", object_id) + library)
        client.fn(function(object_id, name.encode(), library_id=object_id))

    assert b"requires a linked stage" in client.call(MW_CPIPE, struct.pack("<2I", 30, 30), expected=-1)
    mismatch = struct.pack("<4I", 34, 30, 1, 33)
    assert b"matches the call signature" in client.call(MW_VISIBLE_FN, mismatch, expected=-1)
    assert b"no function" in client.call(MW_CPIPE, struct.pack("<2I", 30, 34), expected=-1)
    assert b"length" in client.call(MW_VISIBLE_FN, struct.pack("<3I", 34, 30, 1025), expected=-1)
    for owner, pipe in ((34, 30), (35, 31)):
        client.call(MW_VISIBLE_FN, struct.pack("<6I", owner, 30, 3, 31, 32, 33))
        client.call(MW_CPIPE, struct.pack("<2I", pipe, owner))
    client.call(MW_NEWBUF, struct.pack("<IIQ", 30, 0, 12))

    def binding(*ordinals, owner=34, slot=1):
        return record(MR_VISIBLE_TABLE, struct.pack(f"<{4 + len(ordinals)}I", 2, slot, owner, len(ordinals), *ordinals))

    def dispatch(index, tables, error=None):
        run = (record(MR_BUF, struct.pack("<5I", 30, 0, index, 5, 0))
               + record(MR_CPIPE, struct.pack("<I", 30))
               + record(MR_SETBUF, struct.pack("<4IQ", 2, 0, 30, 0, 0))
               + tables + record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 1, 1, 1, 0)))
        reply = client.call(MW_RUN, run, expected=-1 if error else 0)
        if error:
            assert error in reply, reply
            return None
        return struct.unpack("<5I", reply[HEADER.size:])[-1]

    assert dispatch(0, binding(2, 1)) == 15
    assert dispatch(1, binding(2, 1)) == 7
    assert dispatch(0, binding(2, 1) + binding(1, 2)) == 7

    # A refresh between dispatches must preserve the first dispatch's ordinals.
    client.call(MW_NEWBUF, struct.pack("<IIQ", 31, 0, 12))
    initial = b"".join(record(MR_BUF, struct.pack("<5I", buf, 0, 0, 5, 0)) for buf in (30, 31))
    work = record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 1, 1, 1, 0))
    run = initial + record(MR_CPIPE, struct.pack("<I", 30))
    for buf, ordinal in ((30, 2), (31, 1)):
        run += record(MR_SETBUF, struct.pack("<4IQ", 2, 0, buf, 0, 0)) + binding(ordinal) + work
    reply = client.call(MW_RUN, run)
    expected = b"".join(record(MR_BUF, struct.pack("<5I", buf, 0, 0, 5, result))
                        for buf, result in ((30, 15), (31, 7)))
    assert reply == expected, reply
    assert dispatch(1023, binding(*([0] * 1023 + [2]))) == 15
    for index, ordinals in ((2, (2, 1)), (0xFFFFFFFF, (2, 1)), (0, (0,)), (0, (3,))):
        dispatch(index, binding(*ordinals), b"out-of-bounds, empty or incompatible slot")
    dispatch(0, b"", b"missing or belongs to another pipeline")
    dispatch(0, binding(2) + binding(owner=0), b"missing or belongs to another pipeline")
    dispatch(0, binding(2) + record(MR_BYTES, struct.pack("<3I", 2, 1, 0)), b"missing or belongs to another pipeline")
    dispatch(0, binding(2, owner=35), b"missing or belongs to another pipeline")
    dispatch(0, binding(2, slot=31), b"invalid visible function table record")
    dispatch(0, binding(4), b"invalid linked function ordinal")
    dispatch(0, binding(*([1] * 1025)), b"invalid visible function table record")
    dispatch(0, record(MR_VISIBLE_TABLE, struct.pack("<4I", 2, 1, 34, 1)), b"invalid visible function table record")
    assert dispatch(1, binding(2, 1)) == 7

    client.call(MW_FREE, struct.pack("<4I", MW_FREE_COMPUTE_PIPELINE, 30, MW_FREE_STITCH_STAGE, 34))
    assert b"no function" in client.call(MW_CPIPE, struct.pack("<2I", 30, 34), expected=-1)
    dispatch(0, b"", b"compute pipeline 30 is not on the host")
    # The second pipeline and linked stage remain alive until disconnect.
    print("Visible function tables select 15 and 7 on the host and reject invalid indices, slots, signatures and bindings.")


def check_direct_visible_link(client):
    from selftest import DIRECT_VISIBLE_STAGE, LINK_MODE_STAGE, LINK_MODE_VISIBLE, static_visible_helper
    import metal

    function_id, output = 47, 45
    # The descriptor can carry constants shared with a different function.
    client.fn(function(function_id, b"plus_two", library_id=31,
                       constants=((5, 1, 0, 0, 0),), alias=b"custom_fn"))
    helper_id, indexed_id, named_id = 50, 51, 52
    bitcode = metal.llvm("llvm-as", LINK_MODE_VISIBLE.encode())
    library = metal.pack(metal.wrap(bitcode), "plus_two", ftype=5)
    client.call(MW_LIB, struct.pack("<I", helper_id) + library)
    client.fn(function(helper_id, b"plus_two", library_id=helper_id, alias=b"custom_fn"))
    named_mode = ((b"mode", 1, 0, 0, 0), (99, 1, 0, 0, 0))
    for fn_id, constants in ((indexed_id, ((5, 1, 0, 0, 0),)), (named_id, named_mode)):
        client.fn(function(fn_id, b"plus_two", library_id=helper_id, constants=constants, alias=b"custom_fn"))
    client.call(MW_NEWBUF, struct.pack("<IIQ", output, 0, 4))
    mixed_stage = DIRECT_VISIBLE_STAGE.replace(
        "  %result = call i32 @helper(i32 %mode)",
        "  %stitched = call i32 @graph.MTL_VISIBLE_FN_REF(i32 %mode)\n"
        "  %result = call i32 @helper(i32 %stitched)",
    ) + "\ndeclare i32 @graph.MTL_VISIBLE_FN_REF(i32)\n"

    def dispatch(pipeline_id, value, expected):
        commands = (record(MR_BUF, struct.pack("<3I", output, 0, value))
                    + record(MR_CPIPE, struct.pack("<I", pipeline_id))
                    + record(MR_SETBUF, struct.pack("<4IQ", 2, 0, output, 0, 0))
                    + record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 1, 1, 1, 0)))
        return client.call(MW_RUN, commands, expected=expected)

    cases = (
        (45, 46, DIRECT_VISIBLE_STAGE, MW_VISIBLE_FN, (function_id,), (), 7),
        (48, 49, static_visible_helper(mixed_stage), MW_STITCH_FN, (11, function_id), (), 38),
        (53, 54, LINK_MODE_STAGE, MW_VISIBLE_FN, (helper_id,), named_mode, 6),
        (55, 56, static_visible_helper(LINK_MODE_STAGE.replace(DIRECT_VISIBLE_STAGE, mixed_stage)),
         MW_STITCH_FN, (11, helper_id), named_mode, 37),
    )
    for original, linked, source, op, functions, constants, value in cases:
        bitcode = metal.llvm("llvm-as", source.encode())
        library_data = metal.pack(metal.wrap(bitcode), "direct_kernel", ftype=2)
        client.call(MW_LIB, struct.pack("<I", original) + library_data)
        client.fn(function(original, b"direct_kernel", library_id=original, constants=constants))
        for specialised_id in (indexed_id, named_id):
            specialised_functions = (*functions[:-1], specialised_id)
            reply = client.call(op, struct.pack(f"<{3 + len(functions)}I", linked, original,
                                               len(functions), *specialised_functions), expected=-1)
            assert b"requires an unspecialised visible AIR definition" in reply, reply
        client.call(op, struct.pack(f"<{3 + len(functions)}I", linked, original, len(functions), *functions))
        client.call(MW_CPIPE, struct.pack("<2I", original, linked))

        expected = record(MR_BUF, struct.pack("<3I", output, 0, value))
        assert dispatch(original, 5, 0) == expected
        assert b"shader called an unbound visible function" in dispatch(original, 4, -1)
        assert dispatch(original, 5, 0) == expected
    print("The FIFO pipelines honour named stage constants (5 -> 6, or 5 -> 37 with a stitch graph).")
    print("Both link paths reject visible functions specialised by index or name.")


# Draw vertices 3 through 5 to put the same triangle outside the clip volume.
MIXED_COLOUR_VERTEX_AIR = """
define <4 x float> @v(i32 %id) {
  %corner = urem i32 %id, 3
  %right = icmp eq i32 %corner, 1
  %top = icmp eq i32 %corner, 2
  %outside = icmp uge i32 %id, 3
  %x = select i1 %right, float 1.0, float -1.0
  %y = select i1 %top, float 1.0, float -1.0
  %shift = select i1 %outside, float 4.0, float 0.0
  %clip_x = fadd float %x, %shift
  %p0 = insertelement <4 x float> <float 0.0, float 0.0, float 0.0, float 1.0>, float %clip_x, i32 0
  %p1 = insertelement <4 x float> %p0, float %y, i32 1
  ret <4 x float> %p1
}
!air.vertex = !{!0}
!0 = !{ptr @v, !1, !2}
!1 = !{!3}
!2 = !{!4}
!3 = !{!"air.position", !"air.arg_type_name", !"float4"}
!4 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint"}
"""


# The FIFO uploads MR_TEX records, so read an existing texture via a buffer.
R16_READBACK_AIR = """
define void @read_r16(ptr addrspace(1) %tex, ptr addrspace(1) %out, i32 %id) {
  %x = and i32 %id, 7
  %y = lshr i32 %id, 3
  %cx = insertelement <2 x i32> poison, i32 %x, i32 0
  %xy = insertelement <2 x i32> %cx, i32 %y, i32 1
  %r = call { <4 x i32>, i8 } @air.read_texture_2d.u.v4i32(ptr addrspace(1) %tex, <2 x i32> %xy, i32 0, i32 0)
  %rgba = extractvalue { <4 x i32>, i8 } %r, 0
  %red = extractelement <4 x i32> %rgba, i32 0
  %dst = getelementptr i32, ptr addrspace(1) %out, i32 %id
  store i32 %red, ptr addrspace(1) %dst, align 4
  ret void
}
declare { <4 x i32>, i8 } @air.read_texture_2d.u.v4i32(ptr addrspace(1), <2 x i32>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @read_r16, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read", !"air.arg_type_name", !"texture2d<uint>"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.write", !"air.arg_type_size", i32 4}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint"}
"""


def check_mixed_colour(client):
    from selftest import FS666_PACKED_TABLE, fs666_table_default
    import metal

    assert struct.unpack("<I", client.call(MW_VISIBLE_CAPS, b""))[0] & 2
    for lib, name, source, kind in ((40, "f", FS666_PACKED_TABLE, 1), (41, "v", MIXED_COLOUR_VERTEX_AIR, 0),
                                    (42, "read_r16", R16_READBACK_AIR, 2),
                                    (43, "f", fs666_table_default(0), 1),
                                    (44, "f", fs666_table_default(1), 1)):
        bitcode = metal.llvm("llvm-as", source.encode())
        client.call(MW_LIB, struct.pack("<I", lib) + metal.pack(metal.wrap(bitcode), name, ftype=kind))
    client.fn(function(45, b"v", library_id=41))
    client.fn(function(46, b"read_r16", library_id=42))
    client.call(MW_CPIPE, struct.pack("<2I", 40, 46))
    client.call(MW_NEWBUF, struct.pack("<IIQ", 40, 0, 64 * 4))

    floats, uints = 40, 41
    for texture, fmt in ((floats, 115), (uints, 23)):
        client.call(MW_NEWTEX, struct.pack("<14I", texture, fmt, 2, 8, 8, 1, 1, 5, 1, 1, 0, 0, 0, 0))
    initial = {floats: struct.pack("<4e", .125, .625, 0, 1), uints: struct.pack("<H", 54321)}
    outputs = {floats: struct.pack("<4e", .25, .5, 1, 1), uints: struct.pack("<H", 4660)}

    readback_buffer = struct.pack("<II", 40, 0)
    # Dispatch one thread per texel and output word.
    readback = (record(MR_BUF, readback_buffer + bytes(64 * 4))
                + record(MR_CPIPE, struct.pack("<I", 40))
                + record(MR_SETBUF, struct.pack("<4IQ", 2, 0, 40, 0, 0))
                + record(MR_SETTEX, struct.pack("<3I", 2, 0, uints))
                + record(MR_DISPATCH, struct.pack("<7I", 64, 1, 1, 8, 1, 1, 1)))
    untouched = record(MR_BUF, readback_buffer + struct.pack("<64I", *([54321] * 64)))

    cases = [(40, active, target, enabled, enabled) for active, target, enabled in
             ((floats, 0, False), (uints, 2, False), (uints, 0, False), (floats, 2, False), (uints, 2, True))]
    cases.extend((43 + default, uints, 2, enabled, default if enabled is None else enabled)
                 for default in (0, 1) for enabled in (None, False, True))
    for pipe, (library, active, target, enabled, table_active) in enumerate(cases, 40):
        fragment, owner = pipe + 20, pipe + 40
        constants = ((5, (3 << 6) if active == uints else 0, target << 14, 0, 0),)
        if enabled is not None:
            constants += ((6, 1 << 15, 0, int(enabled) << 15, 0),)
        client.fn(function(fragment, b"f", library_id=library, constants=constants))
        client.call(MW_VISIBLE_FN, struct.pack("<4I", owner, fragment, 1, 32))  # times_three

        other = uints if active == floats else floats
        at_zero, at_two = (active, other) if target == 0 else (other, active)
        client.call(MW_RPIPE, struct.pack("<17I", pipe, 45, owner, 115 if at_zero == floats else 23,
                                        0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 15, 0, 0))

        run = b"".join(record(MR_TEX, struct.pack("<II", tex, 0) + initial[tex] * 64)
                       for tex in (floats, uints))
        begin = (record(MR_RCOLOR, struct.pack("<4i4d", 2, at_two, 1, 1, 0, 0, 0, 0))
                 + record(MR_RBEGIN, struct.pack("<4i4d4id", at_zero, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
                 + record(MR_RPIPE, struct.pack("<I", pipe)))
        run += begin
        draw = record(MR_DRAW, struct.pack("<5I", 3, 0, 3, 1, 0)) + record(MR_REND)
        expected = outputs[active]
        if table_active:
            clipped = record(MR_DRAW, struct.pack("<5I", 3, 3, 3, 1, 0)) + record(MR_REND)
            binding = record(MR_VISIBLE_TABLE, struct.pack("<5I", 1, 1, owner, 1, 1))
            for draw_commands in (draw, clipped):
                assert b"missing or belongs to another pipeline" in client.call(
                    MW_RUN, run + draw_commands, expected=-1)
                assert client.call(MW_RUN, readback) == untouched
            # The same clipped draw with a bound table covers zero pixels.
            client.call(MW_RUN, run + binding + clipped)
            assert client.call(MW_RUN, readback) == untouched
            run += binding
            expected = struct.pack("<H", 15)

        reply = client.call(MW_RUN, run + draw)
        if pipe == 40:
            check_scissor(client, run, begin, draw, floats, initial[floats], reply)
        for texture in (floats, uints):
            original = initial[texture]
            size = len(original) * 64
            assert HEADER.unpack_from(reply) == (MR_TEX, 0, size + 8)
            assert struct.unpack_from("<II", reply, HEADER.size) == (texture, 0)
            data = reply[HEADER.size + 8:HEADER.size + 8 + size]
            if texture == active:
                pixels = [data[i:i + len(original)] for i in range(0, size, len(original))]
                assert set(pixels) == {original, expected}, (pipe, set(pixels))
            else:
                assert data == original * 64, pipe
            reply = reply[HEADER.size + 8 + size:]
        assert not reply
    print("mtlhost preserves the other attachment for float and R16Uint draws at locations 0 and 2.")
    print("Both predicate defaults accept missing inactive tables and reject missing active tables before changing R16Uint pixels.")


RATE_VERTEX = """define <{ <4 x float> }> @rate_vertex(i32 %id) {
  %right = icmp eq i32 %id, 1
  %top = icmp eq i32 %id, 2
  %x = select i1 %right, float 0.75, float -1.0
  %y = select i1 %top, float 1.0, float -1.0
  %p0 = insertelement <4 x float> <float 0.0, float 0.0, float 0.0, float 1.0>, float %x, i32 0
  %p1 = insertelement <4 x float> %p0, float %y, i32 1
  %out = insertvalue <{ <4 x float> }> undef, <4 x float> %p1, 0
  ret <{ <4 x float> }> %out
}
!air.vertex = !{!0}
!0 = !{ptr @rate_vertex, !1, !3}
!1 = !{!2}
!2 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!3 = !{!4}
!4 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"id"}
"""

RATE_PRIM_VERTEX = """define <{ <4 x float>, float }> @rate_prim_vertex(i32 %id) {
  %c1 = icmp eq i32 %id, 1
  %c2 = icmp eq i32 %id, 2
  %c3 = icmp eq i32 %id, 3
  %c4 = icmp eq i32 %id, 4
  %c5 = icmp eq i32 %id, 5
  %c6 = icmp eq i32 %id, 6
  %c7 = icmp eq i32 %id, 7
  %c8 = icmp eq i32 %id, 8
  %c9 = icmp eq i32 %id, 9
  %c10 = icmp eq i32 %id, 10
  %x1 = select i1 %c1, float 0.375, float -0.75
  %x2 = select i1 %c2, float -0.25, float %x1
  %x3 = select i1 %c3, float 0.875, float %x2
  %x4 = select i1 %c4, float -0.875, float %x3
  %x5 = select i1 %c5, float 0.8125, float %x4
  %x6 = select i1 %c6, float -0.25, float %x5
  %x7 = select i1 %c7, float -0.25, float %x6
  %x8 = select i1 %c8, float -0.875, float %x7
  %x9 = select i1 %c9, float 0.625, float %x8
  %x = select i1 %c10, float 0.625, float %x9
  %y1 = select i1 %c1, float 0.25, float 0.75
  %y2 = select i1 %c2, float -0.5, float %y1
  %y3 = select i1 %c3, float -0.5, float %y2
  %y4 = select i1 %c4, float -0.5, float %y3
  %y5 = select i1 %c5, float -0.5, float %y4
  %y6 = select i1 %c6, float 0.875, float %y5
  %y7 = select i1 %c7, float -1.0, float %y6
  %y8 = select i1 %c8, float 0.75, float %y7
  %y9 = select i1 %c9, float 0.75, float %y8
  %y = select i1 %c10, float -1.0, float %y9
  %p0 = insertelement <4 x float> <float 0.0, float 0.0, float 0.0, float 1.0>, float %x, i32 0
  %p1 = insertelement <4 x float> %p0, float %y, i32 1
  %o0 = insertvalue <{ <4 x float>, float }> undef, <4 x float> %p1, 0
  %out = insertvalue <{ <4 x float>, float }> %o0, float 1.0, 1
  ret <{ <4 x float>, float }> %out
}
!air.vertex = !{!0}
!0 = !{ptr @rate_prim_vertex, !1, !4}
!1 = !{!2, !3}
!2 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!3 = !{!"air.point_size", !"air.arg_type_name", !"float", !"air.arg_name", !"point_size"}
!4 = !{!5}
!5 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"id"}
"""

def rate_map_library():
    from runtime_rate_map import INVERSE
    import metal

    fragment = f"""declare <2 x float> @{INVERSE}(<2 x float>, ptr addrspace(2), i32)
define <4 x float> @rate_fragment(<4 x float> %position, ptr addrspace(2) %map) {{
  %xy = shufflevector <4 x float> %position, <4 x float> poison, <2 x i32> <i32 0, i32 1>
  %screen = call <2 x float> @{INVERSE}(<2 x float> %xy, ptr addrspace(2) %map, i32 1)
  %out = shufflevector <2 x float> %xy, <2 x float> %screen, <4 x i32> <i32 0, i32 1, i32 2, i32 3>
  ret <4 x float> %out
}}
!air.fragment = !{{!0}}
!0 = !{{ptr @rate_fragment, !1, !3}}
!1 = !{{!2}}
!2 = !{{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}}
!3 = !{{!4, !5}}
!4 = !{{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4"}}
!5 = !{{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_name", !"metal::rasterization_rate_map_data", !"air.arg_name", !"map"}}
"""
    layered_vertex = (RATE_VERTEX.replace("rate_vertex", "rate_layer_vertex")
                      .replace("<{ <4 x float> }>", "<{ <4 x float>, i32 }>")
                      .replace("i32 %id)", "i32 %id, i32 %layer)")
                      .replace("  ret <{ <4 x float>, i32 }> %out", """  %layered = insertvalue <{ <4 x float>, i32 }> %out, i32 %layer, 1
  ret <{ <4 x float>, i32 }> %layered""")
                      .replace("!1 = !{!2}", "!1 = !{!2, !5}")
                      .replace("!3 = !{!4}", "!3 = !{!4, !6}") +
                      '\n!5 = !{!"air.render_target_array_index", !"air.arg_type_name", !"uint"}'
                      '\n!6 = !{i32 1, !"air.instance_id", !"air.arg_type_name", !"uint"}\n')
    layered_fragment = (fragment.replace("rate_fragment", "rate_layer_fragment")
                        .replace("ptr addrspace(2) %map)", "ptr addrspace(2) %map, i32 %layer)")
                        .replace("%map, i32 1)", "%map, i32 %layer)")
                        .replace("!3 = !{!4, !5}", "!3 = !{!4, !5, !6}") +
                        '\n!6 = !{i32 2, !"air.render_target_array_index", !"air.arg_type_name", !"uint"}\n')
    full_vertex = layered_vertex.replace("rate_layer_vertex", "rate_full_vertex").replace(
        "float 0.75, float -1.0", "float 3.0, float -1.0").replace("float 1.0, float -1.0", "float 5.0, float -1.0")
    masked_fragment = """define <{ <4 x float>, i32 }> @rate_msaa_fragment() {
      ret <{ <4 x float>, i32 }> <{ <4 x float> <float 1.0, float 0.0, float 1.0, float 1.0>, i32 5 }>
    }
    !air.fragment = !{!0}
    !0 = !{ptr @rate_msaa_fragment, !1, !4}
    !1 = !{!2, !3}
    !2 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
    !3 = !{!"air.sample_mask", !"air.arg_type_name", !"uint"}
    !4 = !{}
    """
    solid_fragment = """define <4 x float> @rate_solid_fragment() {
      ret <4 x float> <float 0.25, float 0.75, float 0.5, float 1.0>
    }
    !air.fragment = !{!0}
    !0 = !{ptr @rate_solid_fragment, !1, !3}
    !1 = !{!2}
    !2 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
    !3 = !{}
    """
    triple = 'target triple = "air64_v26-apple-macosx14.0.0"\n'
    stages = (
        ("rate_vertex", 0, RATE_VERTEX), ("rate_fragment", 1, fragment),
        ("rate_prim_vertex", 0, RATE_PRIM_VERTEX),
        ("rate_layer_vertex", 0, layered_vertex), ("rate_layer_fragment", 1, layered_fragment),
        ("rate_full_vertex", 0, full_vertex), ("rate_msaa_fragment", 1, masked_fragment),
        ("rate_solid_fragment", 1, solid_fragment),
        ("tile_store", 2, TILE_STORE),
        ("tile_layer_store", 2, TILE_LAYER_STORE),
        ("tile_msaa_store", 2, TILE_MSAA_STORE),
        ("tile_msaa_read", 2, TILE_MSAA_READ),
        ("tile_persist_write", 2, TILE_PERSIST_WRITE),
        ("tile_persist_read", 2, TILE_PERSIST_READ),
    )
    return metal.pack_multi([
        dict(name=name, type=stage, bitcode=metal.llvm("llvm-as", (triple + ir).encode()))
        for name, stage, ir in stages
    ])


def check_rate_map_pass(client):
    client.call(MW_LIB, struct.pack("<I", 1) + rate_map_library())
    client.fn(function(1, b"rate_vertex"))
    client.fn(function(2, b"rate_fragment"))
    client.call(MW_RPIPE, struct.pack("<17I", 1, 1, 2, 125, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 15, 0, 0))
    for texture, width, height in ((1, 8, 5), (2, 8, 5), (3, 5, 3)):
        client.call(MW_NEWTEX, struct.pack("<14I", texture, 125, 2, width, height, 1, 1, 5, 1, 1, 0, 0, 0, 0))

    # Layer 0 is identity. Layer 1 maps 8 x 4 logical pixels to 6 x 3 physical pixels.
    header = struct.pack("<4I", 0x31524D49, 2, 8, 4)
    identity_edges = struct.pack("<14f", *range(9), *range(5))
    edges = struct.pack("<14f", 0, .5, 1, 1.5, 2, 3, 4, 5, 6, 0, 1, 2, 2.5, 3)
    params = header + identity_edges + edges
    rate = struct.pack("<I", 1) + params
    clear, sentinel = (-1., -2., -3., -4.), (20., 21., 22., 23.)
    initial = struct.pack("<4f", *sentinel) * 40
    draw = b"".join([
        record(MR_RPIPE, struct.pack("<I", 1)),
        record(MR_BYTES, struct.pack("<2i", 1, 0) + params),
        record(MR_DRAW, struct.pack("<5I", 3, 0, 3, 1, 0)),
        record(MR_REND),
    ])

    def begin(texture):
        return record(MR_RBEGIN, struct.pack("<4i4d4id", texture, 2, 1, 0, *clear, 0, 0, 0, 0, 0))

    def unpack_texture(reply, texture, offset=0):
        assert HEADER.unpack_from(reply, offset) == (MR_TEX, 0, len(initial) + 8)
        offset += HEADER.size
        assert struct.unpack_from("<2I", reply, offset) == (texture, 0)
        return list(struct.iter_unpack("<4f", reply[offset + 8:offset + 8 + len(initial)]))

    def upload(texture):
        return record(MR_TEX, struct.pack("<2I", texture, 0) + initial)

    def decode(px, py):
        return (px * 2 if px < 2 else px + 2, py if py < 2 else 2 * py - 2)

    def expected_mapped(custom):
        pixels = []
        for y in range(5):
            for x in range(8):
                if x >= 6 or y >= 3:
                    pixels.append(sentinel)
                    continue
                px, py = x + .5, y + .5
                sx, sy = decode(px, py)
                if custom:
                    # Viewport [1, 7] x [.25, 3.75]. The triangle stops at x = 6.25.
                    covered = (1 <= x < 5 and y < 2 and 1 <= sx < 6.25
                               and .25 + 3.5 * (sx - 1) / 5.25 < sy < 3.75)
                else:
                    covered = sy > 4 * sx / 7
                pixels.append((px, py, sx, sy) if covered else clear)
        return pixels

    prefix = upload(1) + record(MR_RATE_MAP, rate) + begin(1)
    reply = client.call(MW_RUN, prefix + draw)
    assert unpack_texture(reply, 1) == expected_mapped(False), unpack_texture(reply, 1)

    viewport = record(MR_VIEWPORT, struct.pack("<6d", 1, .25, 6, 3.5, 0, 1))
    scissor = record(MR_SCISSOR, struct.pack("<4I", 1, 0, 4, 2))
    # The next pass uses the same pipeline and shader data with no map on its descriptor.
    reply = client.call(MW_RUN, prefix + viewport + scissor + draw + upload(2) + begin(2) + draw)
    assert unpack_texture(reply, 1) == expected_mapped(True), unpack_texture(reply, 1)
    flat = []
    for y in range(5):
        for x in range(8):
            px, py = x + .5, y + .5
            sx, sy = decode(min(px, 6), min(py, 3))
            flat.append((px, py, sx, sy) if py > 5 * px / 7 else clear)
    actual = unpack_texture(reply, 2, HEADER.size + 8 + len(initial))
    assert actual == flat, actual

    malformed = (
        (struct.pack("<I", 2) + params, b"invalid render-pass rate map or layer"),
        (struct.pack("<5I", 1, 0x31524D49, 2, 0, 4) + params[16:], b"invalid render-pass rate map or layer"),
        (rate[:-1], b"invalid render-pass rate map or layer"),
        (b"", b"invalid MR_RATE_MAP length"),
    )
    for payload, reason in malformed:
        assert reason in client.call(MW_RUN, record(MR_RATE_MAP, payload) + begin(1), expected=-1)
    assert b"fit the physical size" in client.call(MW_RUN, record(MR_RATE_MAP, rate) + begin(3), expected=-1)
    for i, name in enumerate(("rate_layer_vertex", "rate_layer_fragment", "rate_full_vertex",
                              "rate_msaa_fragment", "tile_store"), 3):
        client.fn(function(i, name.encode()))

    def texture(i, fmt, typ, samples=1, layers=1):
        client.call(MW_NEWTEX, struct.pack("<14I", i, fmt, typ, 8, 5, 1, layers, 5, 1, samples, 0, 0, 0, 0))

    def pipeline(i, vs, fs, fmt):
        client.call(MW_RPIPE, struct.pack("<17I", i, vs, fs, fmt, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 15, 0, 0))

    def draw_pass(i, instances, bindings=b""):
        return (record(MR_RPIPE, struct.pack("<I", i)) + bindings +
                record(MR_DRAW, struct.pack("<5I", 3, 0, 3, instances, 0)) + record(MR_REND))

    def upload_bytes(i, pixels):
        return record(MR_TEX, struct.pack("<2I", i, 0) + pixels)

    texture(4, 125, 3, layers=2)
    pipeline(2, 3, 4, 125)
    layered = record(MR_RATE_MAP_LAYERS, struct.pack("<I", 2) + params)
    uploaded = upload_bytes(4, initial * 2)
    bindings = record(MR_BYTES, struct.pack("<2i", 1, 0) + params)
    reply = client.call(MW_RUN, uploaded + layered + begin(4) + draw_pass(2, 2, bindings))
    identity = []
    for y in range(5):
        for x in range(8):
            px, py = x + .5, y + .5
            identity.append(sentinel if y >= 4 else (px, py, px, py) if 7 * py > 4 * px else clear)
    expected = b"".join(struct.pack("<4f", *pixel) for pixel in identity + expected_mapped(False))
    assert reply == upload_bytes(4, expected)
    assert b"attachment, layer count" in client.call(MW_RUN, layered + begin(1), expected=-1)
    assert b"invalid render-pass rate map or layer" in client.call(
        MW_RUN, record(MR_RATE_MAP_LAYERS, struct.pack("<I", 3) + params) + begin(4), expected=-1)

    resolve_cases = (
        (70, bytes([10, 20, 30, 40]), bytes([128, 0, 128, 128]), 2 / 255, bytes([129, 0, 128, 128])),
        (115, struct.pack("<4e", 4, 5, 6, 7), struct.pack("<4e", .5, 0, .5, .5),
         2 ** -11, struct.pack("<4e", .50048828125, 0, .5, .5)),
    )
    for fmt, pixel, resolved, tie_clear, tie_resolved in resolve_cases:
        pipeline(3, 5, 6, fmt)
        for layers, slices in ((1, 1), (2, 2), (1, 2)):
            texture(5, fmt, 4 if slices == 1 else 8, samples=4, layers=slices)
            texture(6, fmt, 2 if slices == 1 else 3, layers=slices)
            map_record = record(MR_RATE_MAP, rate) if layers == 1 else layered
            resolve = record(MR_RESOLVE, struct.pack("<4i", 0, 6, 0, 0))
            # Two red samples stay at the clear value. Their mean with two full-red
            # samples is a tie that Metal rounds up.
            single_array_layer = layers < slices
            red = tie_clear if single_array_layer else 0
            msaa_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 5, 2, 2, 0, red, 0, 0, 0, 0, 0, 0, 0, 0))
            reply = client.call(MW_RUN, upload_bytes(6, pixel * 40 * slices) + map_record +
                                resolve + msaa_begin + draw_pass(3, layers))
            sizes = [(6, 3)] if layers == 1 else [(8, 4), (6, 3)]
            if single_array_layer:
                sizes.append((0, 0))
            colour = tie_resolved if single_array_layer else resolved
            expected = b"".join(colour if x < w and y < h else pixel
                                for w, h in sizes for y in range(5) for x in range(8))
            assert reply == upload_bytes(6, expected), (fmt, layers, slices, reply.hex())
            assert b"missing rate-map colour resolve" in client.call(
                MW_RUN, map_record + msaa_begin, expected=-1)
    # A rate change at physical x=1.5 splits a pixel's multisample locations.
    fractional = struct.pack("<4I14f", 0x31524D49, 1, 8, 4,
                             0, .5, 1, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, *range(5))
    assert b"physical pixel boundaries" in client.call(
        MW_RUN, record(MR_RATE_MAP_LAYERS, struct.pack("<I", 1) + fractional) + msaa_begin, expected=-1)

    texture(7, 115, 2)
    client.call(MW_TILEPIPE, struct.pack("<5I", 1, 7, 115, 1, 1))
    tile_size = record(MR_TILE_SIZE, struct.pack("<4I", 4, 4, 6, 3))
    tile_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 7, 2, 1, 0, .5, 0, 0, 1, 0, 0, 0, 0, 0))
    tile = (record(MR_TILEPIPE, struct.pack("<I", 1)) +
            record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) + record(MR_REND))
    reply = client.call(MW_RUN, upload_bytes(7, pixel * 40) + record(MR_RATE_MAP, rate) + tile_size + tile_begin + tile)
    expected = b"".join(pixel if x >= 6 or y >= 3 else struct.pack("<4e", x % 4, y, .25, 1)
                        if x % 4 else struct.pack("<4e", .5, 0, 0, 1) for y in range(5) for x in range(8))
    assert reply == upload_bytes(7, expected)

    # Layered tile dispatch with a 2-layer rate map (different physical sizes per layer: 8x4 and 6x3).
    client.fn(function(9, b"tile_layer_store"))
    client.call(MW_TILEPIPE, struct.pack("<5I", 2, 9, 115, 1, 1))
    texture(8, 115, 3, layers=2)
    layered_tile_size = record(MR_TILE_SIZE, struct.pack("<4I", 4, 4, 8, 4))
    layered_tile_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 8, 2, 1, 0, .5, 0, 0, 1, 0, 0, 0, 0, 0))
    layered_tile = (record(MR_TILEPIPE, struct.pack("<I", 2)) +
                    record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) + record(MR_REND))
    reply = client.call(MW_RUN, upload_bytes(8, pixel * 40 * 2) + layered +
                        layered_tile_size + layered_tile_begin + layered_tile)
    expected_layered = b"".join(
        pixel if x >= w or y >= h else struct.pack("<4e", x % 4, y, .25 + .5 * layer, 1)
        if x % 4 else struct.pack("<4e", .5, 0, 0, 1)
        for layer, (w, h) in enumerate(((8, 4), (6, 3))) for y in range(5) for x in range(8))
    assert reply == upload_bytes(8, expected_layered), reply.hex()

    # Layered tile dispatch without a rate map (2-layer 2DArray RGBA16Float and BGRA8).
    no_rate_tile_size = record(MR_TILE_SIZE, struct.pack("<4I", 4, 4, 0, 0))
    render_layers = record(MR_RENDER_LAYERS, struct.pack("<I", 2))
    reply = client.call(MW_RUN, upload_bytes(8, pixel * 40 * 2) + render_layers +
                        no_rate_tile_size + layered_tile_begin + layered_tile)
    expected_no_rate = b"".join(
        struct.pack("<4e", x % 4, y % 4, .25 + .5 * layer, 1)
        if x % 4 else struct.pack("<4e", .5, 0, 0, 1)
        for layer in range(2) for y in range(5) for x in range(8))
    assert reply == upload_bytes(8, expected_no_rate), reply.hex()

    texture(9, 80, 3, layers=2)
    client.call(MW_TILEPIPE, struct.pack("<5I", 3, 9, 80, 1, 1))
    bgra_tile_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 9, 2, 1, 0, .5, 0, 0, 1, 0, 0, 0, 0, 0))
    bgra_tile = (record(MR_TILEPIPE, struct.pack("<I", 3)) +
                 record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) + record(MR_REND))
    bgra_sentinel = bytes((10, 20, 30, 40))
    reply = client.call(MW_RUN, upload_bytes(9, bgra_sentinel * 40 * 2) + layered +
                        layered_tile_size + bgra_tile_begin + bgra_tile)
    expected_bgra = b"".join(
        bgra_sentinel if x >= w or y >= h else bytes((64 if layer == 0 else 191, min(y, 1) * 255, 255, 255))
        if x % 4 else bytes((0, 0, 128, 255))
        for layer, (w, h) in enumerate(((8, 4), (6, 3))) for y in range(5) for x in range(8))
    assert reply == upload_bytes(9, expected_bgra), reply.hex()

    # Reject layered tile pass on an incompatible format (RGBA32Float) and mismatched tile types.
    assert b"requires a 2D array RGBA16Float" in client.call(
        MW_RUN, layered + layered_tile_size + begin(4), expected=-1)
    assert b"requires a 2D array RGBA16Float" in client.call(
        MW_RUN, render_layers + no_rate_tile_size + tile_begin, expected=-1)

    # 4x MSAA tile read/write (distinct per-sample values + MSAA resolve) without a rate map.
    client.fn(function(10, b"tile_msaa_store"))
    client.fn(function(11, b"tile_msaa_read"))
    client.call(MW_TILEPIPE, struct.pack("<5I", 4, 10, 115, 4, 1))
    client.call(MW_TILEPIPE, struct.pack("<5I", 5, 11, 115, 4, 1))
    texture(10, 115, 4, samples=4)
    texture(11, 115, 2)
    client.call(MW_NEWBUF, struct.pack("<IIQ", 1, 0, 40))
    msaa_tile_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 10, 2, 3, 0, .5, 0, 0, 1, 0, 0, 0, 0, 0))
    msaa_tile_ops = (
        record(MR_TILEPIPE, struct.pack("<I", 4)) +
        record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) +
        record(MR_TILEPIPE, struct.pack("<I", 5)) +
        record(MR_SETBUF, struct.pack("<4IQ", 2, 0, 1, 0, 0)) +
        record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) +
        record(MR_REND)
    )
    reply = client.call(MW_RUN, record(MR_BUF, struct.pack("<2I", 1, 0) + bytes(40)) +
                        upload_bytes(11, pixel * 40) +
                        record(MR_RESOLVE, struct.pack("<4i", 0, 11, 0, 0)) +
                        no_rate_tile_size + msaa_tile_begin + msaa_tile_ops)
    expected_msaa_resolve = b"".join(
        struct.pack("<4e", .5, .1875 * (y % 4), .1875, 1) if x % 4 == 0
        else struct.pack("<4e", .375, .25 * (y % 4), .25, 1)
        for y in range(5) for x in range(8))
    expected_msaa_buf = b"".join((
        struct.pack("<4e", .5, 0, 0, 1),
        struct.pack("<4e", .25, 0, .25, 1),
        struct.pack("<4e", .5, 0, .25, 1),
        struct.pack("<4e", .75, 0, .25, 1),
        struct.pack("<4e", 4, 0, 0, 0),
    ))
    assert reply == record(MR_BUF, struct.pack("<2I", 1, 0) + expected_msaa_buf) + upload_bytes(11, expected_msaa_resolve), reply.hex()

    # Reject sample-count mismatch between single-sample tile pipeline and 4x MSAA attachment.
    bad_msaa_tile = (record(MR_TILEPIPE, struct.pack("<I", 1)) +
                     record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) + record(MR_REND))
    assert b"sample count differs" in client.call(
        MW_RUN, record(MR_RESOLVE, struct.pack("<4i", 0, 11, 0, 0)) +
        no_rate_tile_size + msaa_tile_begin + bad_msaa_tile, expected=-1)

    # Layered 4x MSAA tile dispatch under a 2-layer rate map (physical extents 8x4 and 6x3).
    texture(12, 115, 8, samples=4, layers=2)
    texture(13, 115, 3, layers=2)
    layered_msaa_tile_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 12, 2, 3, 0, .5, 0, 0, 1, 0, 0, 0, 0, 0))
    layered_msaa_tile = (record(MR_TILEPIPE, struct.pack("<I", 4)) +
                         record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) + record(MR_REND))
    reply = client.call(MW_RUN, upload_bytes(13, pixel * 40 * 2) + layered +
                        record(MR_RESOLVE, struct.pack("<4i", 0, 13, 0, 0)) +
                        layered_tile_size + layered_msaa_tile_begin + layered_msaa_tile)
    expected_layered_msaa = b"".join(
        pixel if x >= w or y >= h else (
            struct.pack("<4e", .5, .1875 * (y % 4), .1875 + .375 * layer, 1) if x % 4 == 0
            else struct.pack("<4e", .375, .25 * (y % 4), .25 + .5 * layer, 1))
        for layer, (w, h) in enumerate(((8, 4), (6, 3))) for y in range(5) for x in range(8))
    assert reply == upload_bytes(13, expected_layered_msaa), reply.hex()

    # Layered 4x MSAA BGRA8 tile dispatch under a 2-layer rate map (exercises scatter-pass resolve).
    client.call(MW_TILEPIPE, struct.pack("<5I", 6, 10, 80, 4, 1))
    texture(14, 80, 8, samples=4, layers=2)
    texture(15, 80, 3, layers=2)
    layered_bgra_msaa_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 14, 2, 3, 0, .5, 0, 0, 1, 0, 0, 0, 0, 0))
    layered_bgra_msaa_tile = (record(MR_TILEPIPE, struct.pack("<I", 6)) +
                              record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) + record(MR_REND))
    reply = client.call(MW_RUN, upload_bytes(15, bgra_sentinel * 40 * 2) + layered +
                        record(MR_RESOLVE, struct.pack("<4i", 0, 15, 0, 0)) +
                        layered_tile_size + layered_bgra_msaa_begin + layered_bgra_msaa_tile)
    assert HEADER.unpack_from(reply, 0) == (MR_TEX, 0, 40 * 2 * 4 + 8)
    assert struct.unpack_from("<2I", reply, HEADER.size) == (15, 0)
    actual_bgra_msaa = list(struct.iter_unpack("<4B", reply[HEADER.size + 8:HEADER.size + 8 + 40 * 2 * 4]))
    for layer, (w, h) in enumerate(((8, 4), (6, 3))):
        for y in range(5):
            for x in range(8):
                got = actual_bgra_msaa[(layer * 5 + y) * 8 + x]
                if x >= w or y >= h:
                    assert got == (10, 20, 30, 40), (layer, x, y, got)
                else:
                    exp_r = 128 if x % 4 == 0 else 96
                    exp_g = round((.1875 if x % 4 == 0 else .25) * (y % 4) * 255)
                    exp_b = round(((.1875 + .375 * layer) if x % 4 == 0 else (.25 + .5 * layer)) * 255)
                    for g_ch, e_ch in zip(got, (exp_b, exp_g, exp_r, 255)):
                        assert abs(g_ch - e_ch) <= 1, (layer, x, y, got, (exp_b, exp_g, exp_r, 255))

    # Persistent tile threadgroup memory across two tile dispatches and an intervening fragment draw
    # on a 2-layer 8x5 RGBA16Float pass with 4x4 tiles (2x2 tiles per layer, multiple slots and non-zero offset).
    client.fn(function(12, b"tile_persist_write"))
    client.fn(function(13, b"tile_persist_read"))
    client.fn(function(14, b"rate_solid_fragment"))
    client.call(MW_TILEPIPE, struct.pack("<5I", 7, 12, 115, 1, 1))
    client.call(MW_TILEPIPE, struct.pack("<5I", 8, 13, 115, 1, 1))
    pipeline(5, 5, 14, 115)
    texture(16, 115, 3, layers=2)
    persist_begin = record(MR_RBEGIN, struct.pack("<4i4d4id", 16, 2, 1, 0, .5, 0, 0, 1, 0, 0, 0, 0, 0))
    persist_ops = (
        record(MR_TILEPIPE, struct.pack("<I", 7)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 0)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 1, 128, 128)) +
        record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) +
        record(MR_RPIPE, struct.pack("<I", 5)) +
        record(MR_DRAW, struct.pack("<5I", 3, 0, 3, 2, 0)) +
        record(MR_TILEPIPE, struct.pack("<I", 8)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 0)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 1, 128, 128)) +
        record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) +
        record(MR_REND)
    )
    reply = client.call(MW_RUN, upload_bytes(16, pixel * 40 * 2) + render_layers +
                        no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) +
                        persist_begin + persist_ops)
    expected_persist = b"".join(
        struct.pack("<4e", 1.0 + 2.0 * (x // 4), float((y // 4) + (x % 4)), float(layer + (y % 4)), 1.0)
        for layer in range(2) for y in range(5) for x in range(8))
    assert reply == upload_bytes(16, expected_persist), reply.hex()

    # Non-zero offset aliasing: bind slot 0 and slot 1 both at offset 128 to read tg1 twice.
    alias_ops = (
        record(MR_TILEPIPE, struct.pack("<I", 7)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 0)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 1, 128, 128)) +
        record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) +
        record(MR_TILEPIPE, struct.pack("<I", 8)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 128)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 1, 128, 128)) +
        record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) +
        record(MR_REND)
    )
    reply = client.call(MW_RUN, upload_bytes(16, pixel * 40 * 2) + render_layers +
                        no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) +
                        persist_begin + alias_ops)
    expected_alias = b"".join(
        struct.pack("<4e", 1.0 + 2.0 * (x // 4), float(2 * (x % 4)), float(2 * (y % 4)), 1.0)
        for layer in range(2) for y in range(5) for x in range(8))
    assert reply == upload_bytes(16, expected_alias), reply.hex()

    # New render pass starts with fresh zeroed tile memory (no leak from prior render pass).
    fresh_ops = (
        record(MR_TILEPIPE, struct.pack("<I", 8)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 0)) +
        record(MR_TILE_TGMEM, struct.pack("<i2I", 1, 128, 128)) +
        record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) +
        record(MR_REND)
    )
    reply = client.call(MW_RUN, upload_bytes(16, pixel * 40 * 2) + render_layers +
                        no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) +
                        persist_begin + fresh_ops)
    expected_fresh = struct.pack("<4e", 0.0, 0.0, 0.0, 1.0) * (40 * 2)
    assert reply == upload_bytes(16, expected_fresh), reply.hex()

    # Negative validation for persistent tile threadgroup memory length, alignment, offset, and limits.
    for bad_cmd, expected_err in (
        (record(MR_TILE_TGMEM_LEN, bytes(2)), b"invalid MR_TILE_TGMEM_LEN length"),
        (record(MR_TILE_TGMEM, bytes(8)), b"invalid MR_TILE_TGMEM length"),
        (record(MR_TILE_TGMEM_LEN, struct.pack("<I", 24)), b"invalid render-pass tile threadgroup memory length"),
        (record(MR_TILE_TGMEM_LEN, struct.pack("<I", 0x100000)), b"invalid render-pass tile threadgroup memory length"),
        (render_layers + no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) + persist_begin +
         record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 24, 0)) + record(MR_REND),
         b"invalid tile threadgroup memory length, offset or index"),
        (render_layers + no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) + persist_begin +
         record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 8)) + record(MR_REND),
         b"invalid tile threadgroup memory length, offset or index"),
        (render_layers + no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) + persist_begin +
         record(MR_TILE_TGMEM, struct.pack("<i2I", 8, 128, 0)) + record(MR_REND),
         b"invalid tile threadgroup memory length, offset or index"),
        (render_layers + no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) + persist_begin +
         record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 144)) + record(MR_REND),
         b"exceeds the 256-byte limit"),
        (render_layers + no_rate_tile_size + persist_begin +
         record(MR_TILE_TGMEM, struct.pack("<i2I", 0, 128, 128)) + record(MR_REND),
         b"requires pass threadgroupMemoryLength"),
        (render_layers + no_rate_tile_size + record(MR_TILE_TGMEM_LEN, struct.pack("<I", 256)) + persist_begin +
         record(MR_TILEPIPE, struct.pack("<I", 8)) + record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)) + record(MR_REND),
         b"requires tile threadgroup memory at index 0"),
    ):
        assert expected_err in client.call(MW_RUN, bad_cmd, expected=-1)

    client.fn(function(8, b"rate_prim_vertex"))
    pipeline(4, 8, 2, 125)
    prim_cases = (
        (0, 0, 4, {(0, 0), (3, 1), (1, 2), (5, 2)}),
        (1, 4, 4, {(0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (1, 0), (1, 1)}),
        (2, 8, 3, {(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (4, 1), (4, 2)}),
    )
    for prim, start, count, covered in prim_cases:
        prim_draw = b"".join([
            record(MR_RPIPE, struct.pack("<I", 4)),
            record(MR_BYTES, struct.pack("<2i", 1, 0) + params),
            record(MR_DRAW, struct.pack("<5I", prim, start, count, 1, 0)),
            record(MR_REND),
        ])
        reply = client.call(MW_RUN, prefix + prim_draw)
        expected_prim = []
        for y in range(5):
            for x in range(8):
                if x >= 6 or y >= 3:
                    expected_prim.append(sentinel)
                elif (x, y) in covered:
                    px, py = x + .5, y + .5
                    sx, sy = decode(px, py)
                    expected_prim.append((px, py, sx, sy))
                else:
                    expected_prim.append(clear)
        assert unpack_texture(reply, 1) == expected_prim, (prim, unpack_texture(reply, 1))
    bad_prim = b"".join([
        record(MR_RPIPE, struct.pack("<I", 4)),
        record(MR_BYTES, struct.pack("<2i", 1, 0) + params),
        record(MR_DRAW, struct.pack("<5I", 5, 0, 3, 1, 0)),
        record(MR_REND),
    ])
    assert b"rate-map draws require point, line or triangle primitives" in client.call(
        MW_RUN, prefix + bad_prim, expected=-1)
    print(f"Rate-map triangle/line/point coverage, layered mapping, MSAA resolve and physical tiles match in bounds mode {os.environ.get('INIX_MTL_BOUNDS', '0')}.")


def check_scissor(client, run, begin, draw, texture, original, unscissored):
    offset = HEADER.size + 8
    size = len(original)
    pixels = [unscissored[i:i + size] for i in range(offset, offset + 64 * size, size)]
    x, y, width, height = 1, 4, 3, 3
    clipped = b"".join(pixel if x <= i % 8 < x + width and y <= i // 8 < y + height else original
                       for i, pixel in enumerate(pixels))
    assert clipped != original * 64 and clipped != b"".join(pixels)
    expected = record(MR_TEX, struct.pack("<II", texture, 0) + clipped) + unscissored[offset + 64 * size:]
    scissor = record(MR_SCISSOR, struct.pack("<4I", x, y, width, height))
    assert client.call(MW_RUN, run + scissor + draw) == expected
    assert client.call(MW_RUN, run + scissor + draw + begin + draw) == unscissored
    for payload, reason in ((b"", b"length"), (struct.pack("<4I", 7, 0, 2, 1), b"exceeds the render target")):
        assert reason in client.call(MW_RUN, run + record(MR_SCISSOR, payload), expected=-1)
    assert b"requires a render pass" in client.call(MW_RUN, scissor, expected=-1)
    print("Scissor clips the exact pixels and resets for the next render pass.")


A8_KERNEL = """
define void @alpha(ptr addrspace(1) %image, ptr addrspace(2) %sampler, ptr addrspace(1) %out) {
  %s = call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1) %image, ptr addrspace(2) %sampler, <2 x float> <float 0.25, float 0.5>, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.0, float 0.0, i32 0)
  %sample = extractvalue { <4 x float>, i8 } %s, 0
  store <4 x float> %sample, ptr addrspace(1) %out, align 16
  %r = call { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1) %image, ptr addrspace(2) null, <2 x i32> <i32 1, i32 0>, <2 x i32> zeroinitializer, i32 0, i32 0)
  %pixel = extractvalue { <4 x float>, i8 } %r, 0
  %dst = getelementptr <4 x float>, ptr addrspace(1) %out, i32 1
  store <4 x float> %pixel, ptr addrspace(1) %dst, align 16
  call void @air.write_texture_2d.v4f32(ptr addrspace(1) %image, <2 x i32> zeroinitializer, <4 x float> <float 0.125, float 0.25, float 0.375, float 0.75>, i32 0, i32 0)
  ret void
}
declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)
declare { <4 x float>, i8 } @air.read_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x i32>, <2 x i32>, i32, i32)
declare void @air.write_texture_2d.v4f32(ptr addrspace(1), <2 x i32>, <4 x float>, i32, i32)
!air.kernel = !{!0}
!0 = !{ptr @alpha, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.arg_type_name", !"texture2d<float, read_write>"}
!4 = !{i32 1, !"air.sampler", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"sampler"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.arg_type_name", !"float4"}
"""

A8_FRAGMENT = """
define <4 x float> @alpha_frag() {
  ret <4 x float> <float 0.875, float 0.25, float 0.125, float 0.75>
}
!air.fragment = !{!0}
!0 = !{ptr @alpha_frag, !1, !2}
!1 = !{!3}
!2 = !{}
!3 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
"""


def check_a8(client):
    import metal

    vertex = MIXED_COLOUR_VERTEX_AIR.replace("float 1.0, float -1.0", "float 3.0, float -1.0")
    for lib, name, source, kind in ((70, "alpha", A8_KERNEL, 2), (71, "v", vertex, 0),
                                    (72, "alpha_frag", A8_FRAGMENT, 1)):
        bitcode = metal.llvm("llvm-as", source.encode())
        client.call(MW_LIB, struct.pack("<I", lib) + metal.pack(metal.wrap(bitcode), name, ftype=kind))
        client.fn(function(lib, name.encode(), library_id=lib))

    image, output, sampler = 70, 70, 70
    client.call(MW_NEWTEX, struct.pack("<14I", image, 1, 2, 2, 1, 1, 1, 7, 1, 1, 0, 0, 0, 0))
    client.call(MW_NEWBUF, struct.pack("<IIQ", output, 0, 32))
    client.call(MW_NEWSAMP, struct.pack("<8I", sampler, 0, 0, 0, 0, 0, 0, 1))
    client.call(MW_CPIPE, struct.pack("<2I", 70, 70))

    def texels(data):
        return record(MR_TEX, struct.pack("<2I", image, 0) + data)

    initial = texels(bytes((64, 128)))
    assert client.call(MW_RUN, initial) == initial
    run = initial + b"".join((
        record(MR_BUF, struct.pack("<2I", output, 0) + bytes(32)),
        record(MR_CPIPE, struct.pack("<I", 70)),
        record(MR_SETTEX, struct.pack("<3I", 2, 0, image)),
        record(MR_SETSAMP, struct.pack("<3I", 2, 0, sampler)),
        record(MR_SETBUF, struct.pack("<4IQ", 2, 0, output, 0, 0)),
        record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 1, 1, 1, 0)),
    ))
    reply = client.call(MW_RUN, run)
    written = texels(bytes((191, 128)))
    pixels = record(MR_BUF, struct.pack("<2I8f", output, 0, 0, 0, 0, 64 / 255, 0, 0, 0, 128 / 255))
    assert reply == pixels + written, reply.hex()

    # Each tuple sets blend enable, destination alpha factor, write mask and expected byte.
    for enabled, dst_factor, mask, expected in ((0, 0, 8, 191), (1, 8, 8, 207), (0, 0, 1, 64)):
        client.call(MW_RPIPE, struct.pack("<17I", 70, 71, 72, 1, 0, 1, 1, enabled,
                                        0, 0, 0, 0, 1, dst_factor, mask, 0, 0))
        begin = record(MR_RBEGIN, struct.pack("<4i4d4id", image, 2, 1, 0,
                                              0.125, 0, 0, 0.25, 0, 0, 0, 0, 0))
        assert client.call(MW_RUN, initial + begin + record(MR_REND)) == texels(bytes((64, 64)))
        draw = (record(MR_RPIPE, struct.pack("<I", 70))
                + record(MR_DRAW, struct.pack("<5I", 3, 0, 3, 1, 0)) + record(MR_REND))
        reply = client.call(MW_RUN, initial + begin + draw)
        assert reply == texels(bytes((expected, expected))), (mask, reply.hex())
    print("A8Unorm preserves one byte per texel and passes sample, storage read, write, clear, blend and mask checks.")



def check_texture_swizzle(client):
    import metal

    image, view, output, sampler = 73, 74, 73, 73
    sampled_pipe, storage_pipe = 73, 74
    source = "\n".join(line for line in A8_KERNEL.splitlines() if "@air.write_texture" not in line)
    sampled = source.replace('!"air.read_write", !"air.arg_type_name", !"texture2d<float, read_write>"',
                             '!"air.sample", !"air.arg_type_name", !"texture2d<float, sample>"')
    # The final argument selects a sampled fetch or a storage-image read.
    sampled = sampled.replace("<2 x i32> <i32 1, i32 0>, <2 x i32> zeroinitializer, i32 0, i32 0)",
                              "<2 x i32> <i32 1, i32 0>, <2 x i32> zeroinitializer, i32 0, i32 1)")
    for pipeline, kernel in ((sampled_pipe, sampled), (storage_pipe, source)):
        bitcode = metal.llvm("llvm-as", kernel.encode())
        client.call(MW_LIB, struct.pack("<I", pipeline) + metal.pack(metal.wrap(bitcode), "alpha", ftype=2))
        client.fn(function(pipeline, b"alpha", library_id=pipeline))
        client.call(MW_CPIPE, struct.pack("<2I", pipeline, pipeline))
    client.call(MW_NEWBUF, struct.pack("<IIQ", output, 0, 32))
    client.call(MW_NEWSAMP, struct.pack("<8I", sampler, 0, 0, 0, 0, 0, 0, 1))

    client.call(MW_NEWTEX, struct.pack("<14I", image, 30, 2, 2, 1, 1, 1, 3, 1, 1, 0, 0, 0, 0))
    descriptor = struct.pack("<14I", view, 30, 2, 2, 1, 1, 1, 3, 1, 1, image, 0, 0, 1)
    reply = client.call(MW_NEWTEX_SWIZZLE, descriptor + bytes((2, 2, 6, 3)), expected=-1)
    assert b"invalid texture swizzle channel" in reply, reply
    client.call(MW_NEWTEX_SWIZZLE, descriptor + bytes((2, 2, 2, 3)))
    initial = record(MR_TEX, struct.pack("<2I", image, 0) + bytes((64, 7, 128, 91)))
    buf = record(MR_BUF, struct.pack("<2I", output, 0) + bytes(32))
    expected = (64, 64, 64, 7, 128, 128, 128, 91)
    for pipeline in (sampled_pipe, storage_pipe):
        run = initial + buf + b"".join((
            record(MR_CPIPE, struct.pack("<I", pipeline)),
            record(MR_SETTEX, struct.pack("<3I", 2, 0, view)),
            record(MR_SETSAMP, struct.pack("<3I", 2, 0, sampler)),
            record(MR_SETBUF, struct.pack("<4IQ", 2, 0, output, 0, 0)),
            record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 1, 1, 1, 0)),
        ))
        reply = client.call(MW_RUN, run)
        assert reply[:24] == buf[:24] and reply[56:] == initial, reply.hex()
        pixels = struct.unpack_from("<8f", reply, 24)
        assert all(abs(actual - byte / 255) < 1e-7 for actual, byte in zip(pixels, expected)), (pipeline, pixels)
    print("The RG8 view swizzles samples, sampled fetches and storage reads while preserving the root bytes.")


def check_icon_shaders(client, icon_library, renderbox_library):
    device = client.call(MW_HELLO, b"")
    if not device.startswith(b"iNIX Metal on Vulkan (llvmpipe ("):
        raise RuntimeError(f"Icon mode requires Lavapipe (llvmpipe), but mtlhost selected {device!r}")

    from selftest import FS666_MIXED, FS666_PACKED_TABLE
    import metal

    # Use Apple's compiled functions in a controlled fragment stage. The blend
    # checks a saturated channel, a destination floor and an ordinary sum.
    stitched = FS666_MIXED.replace(
        "  ret <{ <4 x half>, i16 }> <{ <4 x half> <half 0xH3400, half 0xH3800, half 0xH3C00, half 0xH3C00>, i16 4660 }>",
        """  %colour = call <4 x half> @blend.MTL_VISIBLE_FN_REF(
      <4 x half> <half 0xH3A00, half 0xHB400, half 0xH3400, half 0xH3A00>,
      <4 x half> <half 0xH3800, half 0xH3800, half 0xH3800, half 0xH3800>)
  %one = call i32 @word.MTL_VISIBLE_FN_REF()
  %packed = add i32 %one, 4660
  %short = trunc i32 %packed to i16
  %a = insertvalue <{ <4 x half>, i16 }> poison, <4 x half> %colour, 0
  %b = insertvalue <{ <4 x half>, i16 }> %a, i16 %short, 1
  ret <{ <4 x half>, i16 }> %b""",
    ) + """
declare <4 x half> @blend.MTL_VISIBLE_FN_REF(<4 x half>, <4 x half>)
declare i32 @word.MTL_VISIBLE_FN_REF()
"""
    visible = FS666_PACKED_TABLE.replace("call i32 %function(i32 5)", "call i32 %function()")
    vertex = MIXED_COLOUR_VERTEX_AIR.replace("float 1.0, float -1.0", "float 3.0, float -1.0")
    for lib, name, text, kind in ((100, "v", vertex, 0), (101, "f", stitched, 1), (102, "f", visible, 1)):
        bitcode = metal.llvm("llvm-as", text.encode())
        client.call(MW_LIB, struct.pack("<I", lib) + metal.pack(metal.wrap(bitcode), name, ftype=kind))
    client.fn(function(100, b"v", library_id=100))
    for lib, path, name in ((103, icon_library, b"clampedPlusL"),
                            (104, renderbox_library, b"RB::stitch::C1")):
        client.call(MW_LIB, struct.pack("<I", lib) + path.read_bytes())
        client.fn(function(lib, name, library_id=lib))
    descriptor = (struct.pack("<5I", 105, 2, 2, 103, 104)
                  + stitch_graph(b"blend", ((0, (0x80000000, 0x80000001)),), 0)
                  + stitch_graph(b"word", ((1, ()),), 0))
    client.call(MW_STITCH_LIB, descriptor)
    client.fn(function(105, b"blend", library_id=105))
    client.fn(function(106, b"word", library_id=105))
    client.fn(function(107, b"clampedPlusL_v1", library_id=103))
    client.fn(function(108, b"uber_fragment", library_id=104))
    client.call(MW_VISIBLE_FN, struct.pack("<4I", 109, 108, 1, 107))

    float_pixel = struct.pack("<4e", 1, .5, .75, 1)
    integer_pixel = struct.pack("<H", 4661)
    for texture, fmt in ((100, 115), (101, 23)):
        client.call(MW_NEWTEX, struct.pack("<14I", texture, fmt, 2, 8, 8, 1, 1, 5, 1, 1, 0, 0, 0, 0))
    blank = {100: bytes(8), 101: bytes(2)}
    run = b"".join(record(MR_TEX, struct.pack("<II", tex, 0) + pixel * 64) for tex, pixel in blank.items())
    run += record(MR_RCOLOR, struct.pack("<4i4d", 2, 101, 1, 1, 0, 0, 0, 0))
    run += record(MR_RBEGIN, struct.pack("<4i4d4id", 100, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    scissor = record(MR_SCISSOR, struct.pack("<4I", 1, 2, 3, 4))
    draw = scissor + record(MR_DRAW, struct.pack("<5I", 3, 0, 3, 1, 0)) + record(MR_REND)
    cases = ((101, 100, float_pixel), (101, 101, integer_pixel), (102, 101, struct.pack("<H", 1)))
    for pipe, (library, active, colour) in enumerate(cases, 110):
        integer = active == 101
        constants = ((5, 3 << 6 if integer else 0, 2 << 14 if integer else 0, 0, 0),)
        is_table = library == 102
        if is_table:
            constants += ((6, 0, 0, 1 << 15, 0),)
        owner = pipe + 10
        client.fn(function(pipe, b"f", library_id=library, constants=constants))
        if is_table:
            client.call(MW_VISIBLE_FN, struct.pack("<4I", owner, pipe, 1, 104))
        else:
            client.call(MW_STITCH_FN, struct.pack("<5I", owner, pipe, 2, 105, 106))
        client.call(MW_RPIPE, struct.pack("<17I", pipe, 100, owner, 115, 0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 15, 0, 0))
        commands = run + record(MR_RPIPE, struct.pack("<I", pipe))
        if is_table:
            commands += record(MR_VISIBLE_TABLE, struct.pack("<5I", 1, 1, owner, 1, 1))
        expected = b""
        for tex, pixel in blank.items():
            pixels = b"".join(colour if tex == active and 1 <= i % 8 < 4 and 2 <= i // 8 < 6 else pixel
                              for i in range(64))
            expected += record(MR_TEX, struct.pack("<II", tex, 0) + pixels)
        assert client.call(MW_RUN, commands + draw) == expected, (library, active)
    print("RenderBox uber_fragment links to IconRendering clampedPlusL_v1.")
    print("Real IconRendering and RenderBox functions match all pixels in three Lavapipe draws.")


# Distinct tile pixels expose a pipeline compiled with the previous tile extent.
IMAGEBLOCK_AIR = """
%Block = type { ptr addrspace(4) }
define void @imageblock(%Block %block, ptr addrspace(1) %dst, ptr addrspace(1) %size, <2 x i16> %local) {
entry:
  %extent = load <2 x i16>, ptr addrspace(1) %size, align 4
  %xy = icmp ult <2 x i16> %local, %extent
  %in_x = extractelement <2 x i1> %xy, i32 0
  %in_y = extractelement <2 x i1> %xy, i32 1
  %inside = and i1 %in_x, %in_y
  br i1 %inside, label %write, label %sync
write:
  %data = call ptr addrspace(4) @air.imageblock_data(<2 x i16> %local, i32 0, i16 0)
  %pos = uitofp <2 x i16> %local to <2 x float>
  %colour = shufflevector <2 x float> %pos, <2 x float> <float 0.25, float 1.0>, <4 x i32> <i32 0, i32 1, i32 2, i32 3>
  store <4 x float> %colour, ptr addrspace(4) %data, align 16
  br label %sync
sync:
  call void @air.wg.barrier(i32 8, i32 5, i32 1)
  %bits = bitcast <2 x i16> %local to i32
  %leader = icmp eq i32 %bits, 0
  br i1 %leader, label %copy, label %exit
copy:
  %base = call ptr addrspace(4) @air.imageblock_data(<2 x i16> zeroinitializer, i32 0, i16 0)
  call void @air.write_imageblock_slice_to_texture_2d.i16.v4f32(ptr addrspace(1) %dst, ptr addrspace(4) %base, i1 true, <2 x i16> zeroinitializer, <2 x i16> %extent, <2 x i16> zeroinitializer, i16 0, i1 false, i32 2)
  br label %exit
exit:
  ret void
}
declare ptr addrspace(4) @air.imageblock_data(<2 x i16>, i32, i16)
declare void @air.wg.barrier(i32, i32, i32)
declare void @air.write_imageblock_slice_to_texture_2d.i16.v4f32(ptr addrspace(1), ptr addrspace(4), i1, <2 x i16>, <2 x i16>, <2 x i16>, i16, i1, i32)
!air.kernel = !{!0}
!0 = !{ptr @imageblock, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5, !6}
!3 = !{i32 0, !"air.imageblock", !"explicit", !"air.imageblock_data_size", i32 16, !"air.struct_type_info", !7}
!4 = !{i32 1, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.write", !"air.arg_type_name", !"texture2d<float, write>"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"extent"}
!6 = !{i32 3, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}
!7 = !{i32 0, i32 16, i32 0, !"float4", !"colour"}
"""


# A modified matrix needs workgroup scratch before the store reads its elements.
MATRIX_IMAGEBLOCK_AIR = (IMAGEBLOCK_AIR
    .replace("<2 x i16> %local) {", "<2 x i16> %local, ptr addrspace(3) %scratch) {", 1)
    .replace("entry:\n", """entry:
  %matrix = insertelement <64 x float> zeroinitializer, float 1.0, i32 0
  call void @air.simdgroup_matrix_8x8_store.v64f32(<64 x float> %matrix, ptr addrspace(3) %scratch, i64 8, <2 x i64> zeroinitializer, i1 false)
""", 1)
    .replace("!air.kernel =", """declare void @air.simdgroup_matrix_8x8_store.v64f32(<64 x float>, ptr addrspace(3), i64, <2 x i64>, i1)
!air.kernel =""", 1)
    .replace("!2 = !{!3, !4, !5, !6}", "!2 = !{!3, !4, !5, !6, !8}")
    + """!8 = !{i32 4, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_size", i32 4}
""")


def check_imageblock(client):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appletools"))
    import metal

    bitcode = metal.llvm("llvm-as", IMAGEBLOCK_AIR.encode())
    client.call(MW_LIB, struct.pack("<I", 9) + metal.pack(metal.wrap(bitcode), "imageblock"))
    client.call(MW_FN, function(20, b"imageblock", library_id=9))
    client.call(MW_CPIPE, struct.pack("<2I", 4, 20))
    client.call(MW_NEWTEX, struct.pack("<14I", 3, 125, 2, 2, 2, 1, 1, 3, 1, 1, 0, 0, 0, 0))
    client.call(MW_NEWBUF, struct.pack("<IIQ", 3, 0, 12))

    tex_header = struct.pack("<2I", 3, 0)
    bindings = record(MR_CPIPE, struct.pack("<I", 4)) + record(MR_SETTEX, struct.pack("<3I", 2, 0, 3))
    direct = record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 2, 2, 1, 0))
    indirect = record(MR_DISPATCHIND, struct.pack("<IIQ4I", 3, 0, 0, 2, 2, 1, 0))
    groups = record(MR_BUF, struct.pack("<5I", 3, 0, 1, 1, 1))

    def imageblock_size(w, h):
        return record(MR_IMAGEBLOCK_SIZE, struct.pack("<2I", w, h))

    def extent(w, h):
        return record(MR_BYTES, struct.pack("<2I2H", 2, 0, w, h))

    initial = record(MR_TEX, tex_header + bytes(64))
    for w, h, dispatch in ((1, 1, direct), (2, 1, direct), (2, 2, indirect), (1, 2, direct)):
        args = groups if dispatch == indirect else b""
        result = client.call(MW_RUN, initial + args + bindings + imageblock_size(w, h) + extent(w, h) + dispatch)
        pixels = b"".join(struct.pack("<4f", x, y, .25, 1) if x < w and y < h else bytes(16)
                          for y in range(2) for x in range(2))
        # The host returns buffer records ahead of texture records.
        assert result == args + record(MR_TEX, tex_header + pixels), (w, h, result.hex())

    # Run the ordinary pipeline from check_stitch between two different tile extents.
    ordinary_input = record(MR_BUF, struct.pack("<3I", 2, 0, 5))
    ordinary_dispatch = b"".join((
        record(MR_CPIPE, struct.pack("<I", 3)),
        record(MR_SETBUF, struct.pack("<4IQ", 2, 0, 2, 0, 0)),
        record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 1, 1, 1, 0)),
    ))
    result = client.call(MW_RUN, initial + groups + ordinary_input
                         + bindings + imageblock_size(2, 1) + extent(2, 1) + direct
                         + ordinary_dispatch
                         + bindings + imageblock_size(1, 2) + extent(1, 2) + indirect)
    pixels = b"".join(struct.pack("<4f", x, y, .25, 1) for x, y in ((0, 0), (1, 0), (0, 1))) + bytes(16)
    ordinary_output = record(MR_BUF, struct.pack("<3I", 2, 0, 36))
    assert result == groups + ordinary_output + record(MR_TEX, tex_header + pixels), result.hex()

    for args, dispatch in ((b"", direct), (groups, indirect)):
        assert b"requires explicit imageblock dispatch dimensions" in client.call(
            MW_RUN, args + bindings + extent(1, 1) + dispatch, expected=-1)
    assert b"invalid imageblock dimensions" in client.call(MW_RUN, imageblock_size(2, 0), expected=-1)
    oversized = client.call(
        MW_RUN, bindings + imageblock_size(0xffffffff, 0xffffffff) + extent(1, 1) + direct, expected=-1)
    limit_match = re.search(rb"(\d+)-byte shared memory limit", oversized)
    assert limit_match, oversized
    assert b"shared memory limit" in client.call(
        MW_RUN, bindings + imageblock_size(1, 1) + record(MR_TGMEM, struct.pack("<2I", 0, 0xffffffff))
        + extent(1, 1) + direct, expected=-1)
    assert b"invalid MR_IMAGEBLOCK_SIZE length" in client.call(
        MW_RUN, record(MR_IMAGEBLOCK_SIZE, bytes(4)), expected=-1)
    assert b"record runs past the run" in client.call(
        MW_RUN, HEADER.pack(MR_IMAGEBLOCK_SIZE, 0, 0xffffffffffffffff), expected=-1)

    bitcode = metal.llvm("llvm-as", MATRIX_IMAGEBLOCK_AIR.encode())
    client.call(MW_LIB, struct.pack("<I", 10) + metal.pack(metal.wrap(bitcode), "imageblock"))
    client.call(MW_FN, function(21, b"imageblock", library_id=10))
    client.call(MW_CPIPE, struct.pack("<2I", 5, 21))
    matrix_run = (initial + record(MR_CPIPE, struct.pack("<I", 5))
                  + record(MR_SETTEX, struct.pack("<3I", 2, 0, 3)) + imageblock_size(1, 1) + extent(1, 1))
    matrix_dispatch = record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 8, 4, 1, 0))
    limit = int(limit_match[1])
    # At the limit all three allocations fit: a pixel, matrix scratch and user threadgroup memory.
    fitting_tgmem = (limit - 16 - 256) & ~15
    fit = record(MR_TGMEM, struct.pack("<2I", 0, fitting_tgmem))
    assert client.call(MW_RUN, matrix_run + fit + matrix_dispatch) == record(
        MR_TEX, tex_header + struct.pack("<4f", 0, 0, .25, 1) + bytes(48))
    # The extra 16 bytes exceed the limit only when the matrix scratch is counted.
    excess = record(MR_TGMEM, struct.pack("<2I", 0, fitting_tgmem + 16))
    assert b"shared memory limit" in client.call(MW_RUN, matrix_run + excess + matrix_dispatch, expected=-1)
    print("mtlhost checks mixed dispatches, invalid imageblock records and the combined shared memory limit.")


TILE_METADATA = """
%Block = type { ptr addrspace(4) }
!air.kernel = !{!0}
!1 = !{}
!3 = !{i32 0, !"air.imageblock", !"implicit", !"air.struct_type_info", !6, !"air.arg_type_align_size", i32 8}
!4 = !{i32 1, !"air.thread_position_in_threadgroup", !"air.arg_type_name", !"ushort2"}
!6 = !{i32 0, i32 8, i32 0, !"half4", !"colour", !"air.render_target", i32 0}
"""
TILE_STORE = TILE_METADATA + """
define void @tile_store(%Block %block, <2 x i16> %local) {
  %x = extractelement <2 x i16> %local, i32 0
  %keep = icmp eq i16 %x, 0
  br i1 %keep, label %exit, label %write
write:
  %y = extractelement <2 x i16> %local, i32 1
  %hx = uitofp i16 %x to half
  %hy = uitofp i16 %y to half
  %red = insertelement <4 x half> <half 0.0, half 0.0, half 0.25, half 1.0>, half %hx, i32 0
  %colour = insertelement <4 x half> %red, half %hy, i32 1
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %colour, i32 0, <2 x i16> %local, i32 0, i16 0)
  br label %exit
exit:
  ret void
}
declare void @air.store.implicit_imageblock.v4f16(<4 x half>, i32, <2 x i16>, i32, i16)
!0 = !{ptr @tile_store, !1, !2}
!2 = !{!3, !4}
"""
TILE_LAYER_STORE = TILE_METADATA + """
define void @tile_layer_store(%Block %block, <2 x i16> %local, i32 %layer) {
  %x = extractelement <2 x i16> %local, i32 0
  %keep = icmp eq i16 %x, 0
  br i1 %keep, label %exit, label %write
write:
  %y = extractelement <2 x i16> %local, i32 1
  %hx = uitofp i16 %x to half
  %hy = uitofp i16 %y to half
  %hl = uitofp i32 %layer to half
  %lb = fmul half %hl, 0.5
  %b = fadd half %lb, 0.25
  %red = insertelement <4 x half> <half 0.0, half 0.0, half 0.0, half 1.0>, half %hx, i32 0
  %rg = insertelement <4 x half> %red, half %hy, i32 1
  %colour = insertelement <4 x half> %rg, half %b, i32 2
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %colour, i32 0, <2 x i16> %local, i32 0, i16 0)
  br label %exit
exit:
  ret void
}
declare void @air.store.implicit_imageblock.v4f16(<4 x half>, i32, <2 x i16>, i32, i16)
!0 = !{ptr @tile_layer_store, !1, !2}
!2 = !{!3, !4, !5}
!5 = !{i32 2, !"air.render_target_array_index", !"air.arg_type_name", !"uint"}
"""
TILE_MSAA_STORE = TILE_METADATA + """
define void @tile_msaa_store(%Block %block, <2 x i16> %local, i32 %layer) {
entry:
  %ns = call i32 @air.get_num_samples.i32(i32 0)
  %x = extractelement <2 x i16> %local, i32 0
  %y = extractelement <2 x i16> %local, i32 1
  %xzero = icmp eq i16 %x, 0
  %hy = uitofp i16 %y to half
  %g = fmul half %hy, 0.25
  %hl = uitofp i32 %layer to half
  %lb = fmul half %hl, 0.5
  %b = fadd half %lb, 0.25
  br label %loop
loop:
  %s = phi i32 [ 0, %entry ], [ %next, %cont ]
  %szero = icmp eq i32 %s, 0
  %skip = and i1 %xzero, %szero
  br i1 %skip, label %cont, label %write
write:
  %hs = uitofp i32 %s to half
  %r = fmul half %hs, 0.25
  %c0 = insertelement <4 x half> <half 0.0, half 0.0, half 0.0, half 1.0>, half %r, i32 0
  %c1 = insertelement <4 x half> %c0, half %g, i32 1
  %colour = insertelement <4 x half> %c1, half %b, i32 2
  %s16 = trunc i32 %s to i16
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %colour, i32 0, <2 x i16> %local, i32 0, i16 %s16)
  br label %cont
cont:
  %next = add i32 %s, 1
  %more = icmp ult i32 %next, %ns
  br i1 %more, label %loop, label %exit
exit:
  ret void
}
declare i32 @air.get_num_samples.i32(i32)
declare void @air.store.implicit_imageblock.v4f16(<4 x half>, i32, <2 x i16>, i32, i16)
!0 = !{ptr @tile_msaa_store, !1, !2}
!2 = !{!3, !4, !5}
!5 = !{i32 2, !"air.render_target_array_index", !"air.arg_type_name", !"uint"}
"""
TILE_MSAA_READ = TILE_METADATA + """
define void @tile_msaa_read(%Block %block, <2 x i16> %local, <2 x i32> %grid, ptr addrspace(1) %output) {
entry:
  %gx = extractelement <2 x i32> %grid, i32 0
  %gy = extractelement <2 x i32> %grid, i32 1
  %zxy = or i32 %gx, %gy
  %origin = icmp eq i32 %zxy, 0
  br i1 %origin, label %start, label %exit
start:
  %ns = call i32 @air.get_num_samples.i32(i32 0)
  br label %loop
loop:
  %s = phi i32 [ 0, %start ], [ %next, %loop ]
  %s16 = trunc i32 %s to i16
  %colour = call <4 x half> @air.load.implicit_imageblock.v4f16(i32 0, <2 x i16> %local, i32 0, i16 %s16)
  %bits = bitcast <4 x half> %colour to i64
  %dst = getelementptr i64, ptr addrspace(1) %output, i32 %s
  store i64 %bits, ptr addrspace(1) %dst, align 8
  %next = add i32 %s, 1
  %more = icmp ult i32 %next, %ns
  br i1 %more, label %loop, label %done
done:
  %hns = uitofp i32 %ns to half
  %nvec = insertelement <4 x half> zeroinitializer, half %hns, i32 0
  %nbits = bitcast <4 x half> %nvec to i64
  %ndst = getelementptr i64, ptr addrspace(1) %output, i32 %ns
  store i64 %nbits, ptr addrspace(1) %ndst, align 8
  br label %exit
exit:
  ret void
}
declare i32 @air.get_num_samples.i32(i32)
declare <4 x half> @air.load.implicit_imageblock.v4f16(i32, <2 x i16>, i32, i16)
!0 = !{ptr @tile_msaa_read, !1, !2}
!2 = !{!3, !4, !5, !7}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint2"}
!7 = !{i32 3, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8}
"""
TILE_PERSIST_WRITE = TILE_METADATA + """
define void @tile_persist_write(%Block %block, <2 x i16> %local, <2 x i32> %tgid, i32 %layer, ptr addrspace(3) %tg0, ptr addrspace(3) %tg1) {
  %colour = call <4 x half> @air.load.implicit_imageblock.v4f16(i32 0, <2 x i16> %local, i32 0, i16 0)
  %lx16 = extractelement <2 x i16> %local, i32 0
  %ly16 = extractelement <2 x i16> %local, i32 1
  %lx = zext i16 %lx16 to i32
  %ly = zext i16 %ly16 to i32
  %row = mul i32 %ly, 4
  %idx = add i32 %row, %lx
  %tx = extractelement <2 x i32> %tgid, i32 0
  %ty = extractelement <2 x i32> %tgid, i32 1
  %c0 = extractelement <4 x half> %colour, i32 0
  %htx = uitofp i32 %tx to half
  %hty = uitofp i32 %ty to half
  %hl = uitofp i32 %layer to half
  %r0 = fadd half %c0, %htx
  %v0 = insertelement <4 x half> <half 0.0, half 0.0, half 0.0, half 1.0>, half %r0, i32 0
  %v1 = insertelement <4 x half> %v0, half %hty, i32 1
  %v2 = insertelement <4 x half> %v1, half %hl, i32 2
  %p0 = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg0, i32 %idx
  store <4 x half> %v2, ptr addrspace(3) %p0, align 8
  call void @air.wg.barrier(i32 2, i32 1)
  %peer = xor i32 %idx, 1
  %pp = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg0, i32 %peer
  %pv = load <4 x half>, ptr addrspace(3) %pp, align 8
  %pr = extractelement <4 x half> %pv, i32 0
  %hlx = uitofp i32 %lx to half
  %hly = uitofp i32 %ly to half
  %w0 = insertelement <4 x half> <half 0.0, half 0.0, half 0.0, half 1.0>, half %pr, i32 0
  %w1 = insertelement <4 x half> %w0, half %hlx, i32 1
  %w2 = insertelement <4 x half> %w1, half %hly, i32 2
  %p1 = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg1, i32 %idx
  store <4 x half> %w2, ptr addrspace(3) %p1, align 8
  ret void
}
declare <4 x half> @air.load.implicit_imageblock.v4f16(i32, <2 x i16>, i32, i16)
declare void @air.wg.barrier(i32, i32)
!0 = !{ptr @tile_persist_write, !1, !2}
!2 = !{!3, !4, !5, !7, !8, !9}
!5 = !{i32 2, !"air.threadgroup_position_in_grid", !"air.arg_type_name", !"uint2"}
!7 = !{i32 3, !"air.render_target_array_index", !"air.arg_type_name", !"uint"}
!8 = !{i32 4, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_name", !"half4"}
!9 = !{i32 5, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_name", !"half4"}
"""
TILE_PERSIST_READ = TILE_METADATA + """
define void @tile_persist_read(%Block %block, <2 x i16> %local, ptr addrspace(3) %tg0, ptr addrspace(3) %tg1) {
  %lx16 = extractelement <2 x i16> %local, i32 0
  %ly16 = extractelement <2 x i16> %local, i32 1
  %lx = zext i16 %lx16 to i32
  %ly = zext i16 %ly16 to i32
  %row = mul i32 %ly, 4
  %idx = add i32 %row, %lx
  %p0 = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg0, i32 %idx
  %p1 = getelementptr inbounds <4 x half>, ptr addrspace(3) %tg1, i32 %idx
  %a = load <4 x half>, ptr addrspace(3) %p0, align 8
  %b = load <4 x half>, ptr addrspace(3) %p1, align 8
  %sum = fadd <4 x half> %a, %b
  %out = insertelement <4 x half> %sum, half 1.0, i32 3
  call void @air.store.implicit_imageblock.v4f16(<4 x half> %out, i32 0, <2 x i16> %local, i32 0, i16 0)
  ret void
}
declare void @air.store.implicit_imageblock.v4f16(<4 x half>, i32, <2 x i16>, i32, i16)
!0 = !{ptr @tile_persist_read, !1, !2}
!2 = !{!3, !4, !5, !7}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 3, !"air.arg_type_name", !"half4"}
!7 = !{i32 3, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 3, !"air.arg_type_name", !"half4"}
"""
TILE_LOAD = TILE_METADATA + """
define void @tile_load(%Block %block, <2 x i16> %local, <2 x i32> %grid, ptr addrspace(1) %output) {
  %colour = call <4 x half> @air.load.implicit_imageblock.v4f16(i32 0, <2 x i16> %local, i32 0, i16 0)
  %bits = bitcast <4 x half> %colour to i64
  %x = extractelement <2 x i32> %grid, i32 0
  %y = extractelement <2 x i32> %grid, i32 1
  %row = mul i32 %y, 16
  %index = add i32 %row, %x
  %pixel = getelementptr i64, ptr addrspace(1) %output, i32 %index
  store i64 %bits, ptr addrspace(1) %pixel, align 8
  ret void
}
declare <4 x half> @air.load.implicit_imageblock.v4f16(i32, <2 x i16>, i32, i16)
!0 = !{ptr @tile_load, !1, !2}
!2 = !{!3, !4, !5, !7}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint2"}
!7 = !{i32 3, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8}
"""


def check_implicit_tile(client, output):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appletools"))
    import metal

    store_path = output / "tile_store.metallib"
    for i, name, air in ((11, "tile_store", TILE_STORE), (12, "tile_load", TILE_LOAD)):
        library = metal.pack(metal.wrap(metal.llvm("llvm-as", air.encode())), name)
        if name == "tile_store":
            store_path.write_bytes(library)
        client.call(MW_LIB, struct.pack("<I", i) + library)
        client.call(MW_FN, function(i + 20, name.encode(), library_id=i))
        assert b"requires a render-pass tile pipeline" in client.call(
            MW_CPIPE, struct.pack("<2I", i, i + 20), expected=-1)
        assert client.call(MW_TILEPIPE, struct.pack("<5I", i, i + 20, 115, 1, 1)) == b""

    barrier_air = TILE_STORE.replace(
        "  ret void", "  call void @air.simdgroup.barrier(i32 2, i32 5, i32 1)\n  ret void",
    ) + "\ndeclare void @air.simdgroup.barrier(i32, i32, i32)\n"
    barrier_library = metal.pack(metal.wrap(metal.llvm("llvm-as", barrier_air.encode())), "tile_store")
    (output / "tile_barrier.metallib").write_bytes(barrier_library)

    shuffle_air = TILE_STORE.replace(
        "  br i1 %keep, label %exit, label %write", "  br label %write",
    ).replace(
        "  call void @air.store.implicit_imageblock.v4f16(<4 x half> %colour",
        "  %size = call i16 @air.get_simdgroup_size.i16()\n"
        "  %shifted = call <4 x half> @air.simd_shuffle_and_fill_down.v4f16("
        "<4 x half> %colour, <4 x half> <half 0.5, half 0.75, half 0.125, half 1.0>, i16 9, i16 %size)\n"
        "  call void @air.store.implicit_imageblock.v4f16(<4 x half> %shifted",
    ) + """
declare i16 @air.get_simdgroup_size.i16()
declare <4 x half> @air.simd_shuffle_and_fill_down.v4f16(<4 x half>, <4 x half>, i16, i16)
"""
    shuffle_library = metal.pack(metal.wrap(metal.llvm("llvm-as", shuffle_air.encode())), "tile_store")
    (output / "tile_shuffle.metallib").write_bytes(shuffle_library)

    for tid, fmt, kind, width, height, samples in (
        (5, 115, 2, 11, 5, 1), (6, 70, 2, 11, 5, 1),
        (7, 115, 2, 4, 4, 1), (8, 115, 4, 11, 5, 4),
    ):
        client.call(MW_NEWTEX, struct.pack("<14I", tid, fmt, kind, width, height, 1, 1, 4, 1, samples, 0, 0, 0, 0))
    client.call(MW_NEWBUF, struct.pack("<IIQ", 4, 0, 16 * 8 * 8))

    def begin(target, store=1):
        return record(MR_RBEGIN, struct.pack("<4I4d4Id", target, 2, store, 0, .5, .75, .125, 1, 0, 0, 0, 0, 1))

    size = record(MR_TILE_SIZE, struct.pack("<4I", 8, 4, 0, 0))
    writer = record(MR_TILEPIPE, struct.pack("<I", 11))
    reader = record(MR_TILEPIPE, struct.pack("<I", 12))
    dispatch = record(MR_DISPATCH_TILE, struct.pack("<3I", 8, 4, 1))
    texture = struct.pack("<2I", 5, 0)
    buf = struct.pack("<2I", 4, 0)
    bindings = record(MR_SETBUF, struct.pack("<4IQ", 2, 0, 4, 0, 0))

    def pixel(x, y):
        if x >= 11 or y >= 5:
            return bytes(8)
        if x % 8 == 0:
            return struct.pack("<4e", .5, .75, .125, 1)
        return struct.pack("<4e", x % 8, y % 4, .25, 1)

    uploads = record(MR_TEX, texture + bytes(11 * 5 * 8)) + record(MR_BUF, buf + bytes(16 * 8 * 8))
    response = client.call(MW_RUN, uploads + size + begin(5, store=0) + writer + dispatch
                           + reader + bindings + dispatch + record(MR_REND))
    readback = b"".join(pixel(x, y) for y in range(8) for x in range(16))
    header = HEADER.unpack_from(response)
    assert header == (MR_BUF, 0, len(buf) + len(readback)), header
    assert response[:HEADER.size + header[2]] == record(MR_BUF, buf + readback)

    response = client.call(MW_RUN, uploads + size + begin(5) + writer + dispatch + record(MR_REND))
    pixels = b"".join(pixel(x, y) for y in range(5) for x in range(11))
    assert response == record(MR_BUF, buf + bytes(len(readback))) + record(MR_TEX, texture + pixels)

    # A partial tile write must preserve the render clear in both BGRA8 formats.
    for tid, pid, fmt, clear, blue in (
        (9, 13, 80, (32, 191, 128, 255), 64),
        (10, 14, 81, (99, 225, 188, 255), 137),
    ):
        client.call(MW_NEWTEX, struct.pack("<14I", tid, fmt, 2, 11, 5, 1, 1, 4, 1, 1, 0, 0, 0, 0))
        client.call(MW_TILEPIPE, struct.pack("<5I", pid, 31, fmt, 1, 1))
        bgra = struct.pack("<2I", tid, 0)
        upload = record(MR_TEX, bgra + bytes(11 * 5 * 4))
        bgra_writer = record(MR_TILEPIPE, struct.pack("<I", pid))
        expected = b"".join(bytes(clear if x % 8 == 0 else (blue, min(y % 4, 1) * 255, 255, 255))
                            for y in range(5) for x in range(11))
        response = client.call(MW_RUN, upload + size + begin(tid) + bgra_writer + dispatch + record(MR_REND))
        prefix = record(MR_TEX, bgra + expected)[:-len(expected)]
        assert response.startswith(prefix) and len(response) == len(prefix) + len(expected)
        actual = response[len(prefix):]
        if fmt == 80:
            assert actual == expected
        else:
            assert all(abs(a - b) <= 1 for a, b in zip(actual, expected)), (actual, expected)
        assert b"tile pipeline colour format differs" in client.call(
            MW_RUN, upload + size + begin(tid) + writer + dispatch + record(MR_REND), expected=-1)

    # A view must use its own format for both the tile load and the tile store.
    for root, view, base_fmt, fmt, pid, reader_pid, blue, linear_blue in (
        (40, 41, 80, 81, 14, 40, 137, .0513),
        (42, 43, 81, 80, 13, 42, 64, 64 / 255),
    ):
        client.call(MW_NEWTEX, struct.pack("<14I", root, base_fmt, 2, 11, 5, 1, 1, 4, 1, 1, 0, 0, 0, 0))
        client.call(MW_NEWTEX, struct.pack("<14I", view, fmt, 2, 11, 5, 1, 1, 4, 1, 1, root, 0, 0, 1))
        client.call(MW_TILEPIPE, struct.pack("<5I", reader_pid, 32, fmt, 1, 1))
        raw = bytes((64, 0, 255, 255))
        bgra = struct.pack("<2I", root, 0)
        upload = record(MR_TEX, bgra + raw * (11 * 5))
        load = record(MR_RBEGIN, struct.pack("<4I4d4Id", view, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1))
        bgra_reader = record(MR_TILEPIPE, struct.pack("<I", reader_pid))
        response = client.call(MW_RUN, record(MR_BUF, buf + bytes(len(readback))) + upload
                               + size + load + bgra_reader + bindings + dispatch + record(MR_REND))
        half_pixel = struct.unpack_from("<4e", response, HEADER.size + len(buf))
        assert abs(half_pixel[2] - linear_blue) < .001, (base_fmt, fmt, half_pixel)

        bgra_writer = record(MR_TILEPIPE, struct.pack("<I", pid))
        response = client.call(MW_RUN, upload + size + load + bgra_writer + dispatch + record(MR_REND))
        pixels = response[HEADER.size + len(bgra):]
        assert pixels[:4] == raw, (base_fmt, fmt, pixels[:4])
        written = tuple(pixels[4:8])
        tolerance = 0 if fmt == 80 or "lvp_icd" in os.environ.get("VK_DRIVER_FILES", "") else 1
        assert abs(written[0] - blue) <= tolerance and written[1:] == (0, 255, 255), (base_fmt, fmt, written)
    print("BGRA8 texture views decode tile loads and encode tile stores in the attachment format.")

    secondary = record(MR_RCOLOR, struct.pack("<4I4d", 1, 7, 2, 1, 0, 0, 0, 0))
    mismatched = record(MR_TILE_SIZE, struct.pack("<4I", 8, 4, 12, 5))
    for commands, error in (
        (size + secondary + begin(0), b"requires colour attachment 0"),
        (size + begin(6), b"requires a 2D RGBA16Float"),
        (size + secondary + begin(5), b"attachment dimensions differ"),
        (mismatched + begin(5), b"dimensions differ from colour attachment 0"),
        (size + secondary + begin(8), b"attachment sample counts differ"),
        (size + begin(8) + writer + dispatch, b"sample count differs from colour attachment 0"),
        (writer + dispatch, b"active tile render pass"),
        (size + begin(5) + writer + record(MR_DISPATCH_TILE, struct.pack("<3I", 4, 4, 1)),
         b"threadgroup dimensions do not match"),
        (record(MR_TILE_SIZE, bytes(4)), b"invalid MR_TILE_SIZE length"),
        (record(MR_TILEPIPE, bytes(3)), b"invalid MR_TILEPIPE length"),
        (record(MR_DISPATCH_TILE, bytes(16)), b"invalid MR_DISPATCH_TILE length"),
    ):
        assert error in client.call(MW_RUN, commands, expected=-1)
    client.call(MW_FREE, struct.pack("<2I", 4, 11))
    assert b"tile pipeline 11 is not on the host" in client.call(MW_RUN, size + begin(5) + writer, expected=-1)
    print("Tile dispatch preserves clear pixels, writes exact half bits, reads padded edges, and rejects incompatible passes.")


def check_native_half_shuffle(client):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appletools"))
    import metal

    air = """
define void @half_shuffle(ptr addrspace(1) %output, i32 %index) {
  %value = uitofp i32 %index to half
  %data = insertelement <4 x half> <half 0.0, half 0.25, half 0.5, half 1.0>, half %value, i32 0
  %fill = insertelement <4 x half> <half 0.0, half 1.0, half 0.5, half 0.25>, half %value, i32 0
  %shuffled = call <4 x half> @air.simd_shuffle_and_fill_down.v4f16(<4 x half> %data, <4 x half> %fill, i16 1, i16 4)
  %bits = bitcast <4 x half> %shuffled to i64
  %dest = getelementptr i64, ptr addrspace(1) %output, i32 %index
  store i64 %bits, ptr addrspace(1) %dest, align 8
  ret void
}
declare <4 x half> @air.simd_shuffle_and_fill_down.v4f16(<4 x half>, <4 x half>, i16, i16)
!air.kernel = !{!0}
!0 = !{ptr @half_shuffle, !1, !2}
!1 = !{}
!2 = !{!3, !4}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 8}
!4 = !{i32 1, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint"}
"""
    library = metal.pack(metal.wrap(metal.llvm("llvm-as", air.encode())), "half_shuffle")
    object_id = 90
    client.call(MW_LIB, struct.pack("<I", object_id) + library)
    client.call(MW_FN, function(object_id, b"half_shuffle", library_id=object_id))
    client.call(MW_CPIPE, struct.pack("<2I", object_id, object_id))
    client.call(MW_NEWBUF, struct.pack("<IIQ", object_id, 0, 64))
    buffer = struct.pack("<2I", object_id, 0)
    run = (record(MR_BUF, buffer + bytes(64)) + record(MR_CPIPE, struct.pack("<I", object_id))
           + record(MR_SETBUF, struct.pack("<4IQ", 2, 0, object_id, 0, 0))
           + record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 8, 1, 1, 0)))
    expected = b"".join(struct.pack("<4e", *pixel) for base in (0, 4)
                        for pixel in ((base + 1, .25, .5, 1), (base + 2, .25, .5, 1),
                                      (base + 3, .25, .5, 1), (base, 1, .5, .25)))
    assert client.call(MW_RUN, run) == record(MR_BUF, buffer + expected)
    print("Lavapipe executes native half4 subgroup shuffle and fill with exact results.")


def check_quartz_tiles(client, metallib):
    """Check all iOS 27 QuartzCore tile shaders with exact pixel and buffer oracles."""
    def pixels(width, height, pixel):
        return b"".join(struct.pack("<4e", *pixel(x, y)) for y in range(height) for x in range(width))


    def colour(x, y):
        return ((x * 3 + y * 5) % 16 / 16, (x + y) % 8 / 16, y % 4 / 16, 1)


    def half(value):
        return struct.unpack("<e", struct.pack("<e", value))[0]


    def texture(client, index, width, height, usage):
        client.call(MW_NEWTEX, struct.pack("<14I", index, 115, 2, width, height, 1, 1, usage, 1, 1, 0, 0, 0, 0))


    def transfer(kind, index, data):
        return record(kind, struct.pack("<2I", index, 0) + data)


    def arg(index, data):
        return record(MR_BYTES, struct.pack("<2I", 2, index) + data)

    assert client.call(MW_LIB, struct.pack("<I", 20) + metallib.read_bytes()) == struct.pack("<I", 228)
    texture(client, 20, 32, 32, 4)
    texture(client, 21, 61, 7, 4)
    texture(client, 22, 96, 8, 1)
    texture(client, 23, 32, 32, 3)
    client.call(MW_NEWBUF, struct.pack("<IIQ", 20, 0, 16 * 8))

    def run(name, target, tile_size, threads, uploads, bindings, kind, index, expected):
        client.call(MW_FN, function(30, name.encode(), library_id=20))
        client.call(MW_TILEPIPE, struct.pack("<5I", 30, 30, 115, 1, 0))
        commands = (uploads + record(MR_TILE_SIZE, struct.pack("<4I", *tile_size, 0, 0))
                    + record(MR_RBEGIN, struct.pack("<4I4d4Id", target, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1))
                    + record(MR_TILEPIPE, struct.pack("<I", 30)) + bindings
                    + record(MR_DISPATCH_TILE, struct.pack("<3I", *threads, 1)) + record(MR_REND))
        response = client.call(MW_RUN, commands)
        replies = {}
        while response:
            tag, _, size = HEADER.unpack_from(response)
            handle, _ = struct.unpack_from("<2I", response, HEADER.size)
            end = HEADER.size + size
            replies[tag, handle] = response[HEADER.size + 8:end]
            response = response[end:]
        actual = replies[kind, index]
        if actual != expected:
            difference = next((i for i, (a, b) in enumerate(zip(actual, expected)) if a != b), 0) // 8 * 8
            raise AssertionError((name, len(actual), len(expected), difference // 8,
                                  actual[difference:difference + 8].hex(), expected[difference:difference + 8].hex()))
        print(f"{name} matched {len(expected) // 8} exact records", flush=True)

    for taps in (5, 7, 11, 15, 19, 23, 27):
        uploads = (transfer(MR_TEX, 21, bytes(61 * 7 * 8))
                   + transfer(MR_TEX, 22, pixels(96, 8, colour)))
        bindings = (record(MR_SETTEX, struct.pack("<3I", 2, 0, 22))
                    + arg(0, struct.pack("<5He", 0, 0, 32, 0, 1, 1))
                    + arg(1, struct.pack(f"<{taps}e", *([1 / 32] * taps))))

        def blur(x, y):
            return tuple(sum(samples) / 32 for samples in zip(*(colour(x + j, y) for j in range(taps))))

        run(f"tile_simd_blur_{taps}", 21, (32, 4), (32, 4), uploads, bindings,
            MR_TEX, 21, pixels(61, 7, blur))

    initial = transfer(MR_TEX, 20, pixels(32, 32, colour))
    for factor in (1, 2, 4, 8):
        uploads = initial + transfer(MR_TEX, 23, bytes(32 * 32 * 8))
        bindings = (record(MR_SETTEX, struct.pack("<3I", 2, 0, 23))
                    + arg(6, struct.pack("<e", 1)) + arg(9, bytes(4)))

        def downsample(x, y):
            if x >= 32 // factor or y >= 32 // factor:
                return (0, 0, 0, 0)
            samples = [colour(x * factor + dx, y * factor + dy)
                       for dy in range(factor) for dx in range(factor)]
            return tuple(sum(channel) / (factor * factor) for channel in zip(*samples))

        threads = 16 if factor < 8 else 8
        run(f"tile_downsample_{factor}", 20, (32, 32), (threads, threads), uploads, bindings,
            MR_TEX, 23, pixels(32, 32, downsample))

    def luma_input(x, y):
        return (colour(x, y)[0], 0, 0, 1)

    uploads = transfer(MR_TEX, 20, pixels(32, 32, luma_input)) + transfer(MR_BUF, 20, bytes(16 * 8))
    bindings = arg(0, struct.pack("<4H", 31, 29, 1, 0)) + record(MR_SETBUF, struct.pack("<4IQ", 2, 2, 20, 0, 0))
    coefficient = half(.212646)
    for quad in (False, True):
        group_width, group_height, block = (2, 2, 4) if quad else (16, 2, 2)
        result = bytearray()
        for gy in range(0, 32 // block, group_height):
            for gx in range(0, 32 // block, group_width):
                luma, coverage = 0, 0
                for y in range(gy, gy + group_height):
                    for x in range(gx, gx + group_width):
                        samples = [luma_input(x * block + dx, y * block + dy)[0]
                                   for dy in range(block) for dx in range(block)
                                   if x * block + dx < 31 and y * block + dy < 29]
                        luma += half(sum(samples) * coefficient)
                        coverage += len(samples)
                result.extend(struct.pack("<2f", luma, coverage))
        threads = 8 if quad else 16
        run("tile_average_luma_quad" if quad else "tile_average_luma", 20, (32, 32), (threads, threads),
            uploads, bindings, MR_BUF, 20, bytes(result).ljust(16 * 8, b"\0"))


def check_quartz_screenshot(client, metallib, output, writer):
    """Run the explicit backdrop imageblock and implicit blur on the wire."""
    darwinuser = Path(__file__).resolve().parents[1] / "darwinuser"
    sys.path.insert(0, str(darwinuser))
    import imgcmp
    import simlaunch

    caps, = struct.unpack("<I", client.call(MW_COMPOSITOR_CAPS, b""))
    assert caps & 1, "the bridge must advertise BGRA8 tile rendering"
    assert not caps & 6, "Lavapipe must not advertise native 32-lane SIMD collectives"

    width, height, source_width = 61, 35, 96
    source, target = 22, 24
    client.call(MW_LIB, struct.pack("<I", 20) + metallib.read_bytes())
    client.call(MW_NEWTEX, struct.pack("<14I", target, 80, 2, width, height, 1, 1, 4, 1, 1, 0, 0, 0, 0))
    client.call(MW_NEWTEX, struct.pack("<14I", source, 115, 2, source_width, height, 1, 1, 3, 1, 1, 0, 0, 0, 0))
    client.call(MW_FN, function(30, b"tile_simd_blur_5", library_id=20))
    client.call(MW_TILEPIPE, struct.pack("<5I", 30, 30, 80, 1, 1))

    def arg(slot, data):
        return record(MR_BYTES, struct.pack("<2I", 2, slot) + data)

    def bind(slot, texture):
        return record(MR_SETTEX, struct.pack("<3I", 2, slot, texture))

    def colour(x, y):
        return ((x % 8) / 8, (y % 4) / 4, .75, 1)

    src = struct.pack("<2I", source, 0)
    dst = struct.pack("<2I", target, 0)
    source_pixels = b"".join(struct.pack("<4e", *colour(x, y))
                             for y in range(height) for x in range(source_width))
    uploads = (record(MR_TEX, src + source_pixels) + record(MR_TEX, dst + bytes(width * height * 4)))
    blur = (record(MR_TILE_SIZE, struct.pack("<4I", 32, 4, width, height))
            + record(MR_RBEGIN, struct.pack("<4I4d4Id", target, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1))
            + record(MR_TILEPIPE, struct.pack("<I", 30)) + bind(0, source)
            + arg(0, struct.pack("<5He", 0, 0, 32, 0, 1, 1))
            + arg(1, struct.pack("<5e", *([1 / 8] * 5)))
            + record(MR_DISPATCH_TILE, struct.pack("<3I", 32, 4, 1)) + record(MR_REND))

    for variant in ("lph", "lpf"):
        name = f"backdrop_capture_compute_tile_{variant}"
        client.call(MW_FN, function(31, name.encode(), library_id=20))
        client.call(MW_CPIPE, struct.pack("<2I", 31, 31))
        # Clear one 32-by-32 imageblock at a nonzero destination offset.
        backdrop = (record(MR_CPIPE, struct.pack("<I", 31)) + bind(0, source) + bind(1, source)
                    + arg(0, struct.pack("<4I", 4, 1, 0, 1) + bytes(80))
                    + arg(2, bytes(512)) + record(MR_IMAGEBLOCK_SIZE, struct.pack("<2I", 32, 32))
                    + record(MR_DISPATCH, struct.pack("<7I", 1, 1, 1, 32, 32, 1, 0)))

        def masked_colour(x, y):
            return (0, 0, 0, 0) if 4 <= x < 36 and 1 <= y < 33 else colour(x, y)

        expected_source = b"".join(struct.pack("<4e", *masked_colour(x, y))
                                   for y in range(height) for x in range(source_width))
        response = client.call(MW_RUN, uploads + backdrop + blur)
        source_reply = record(MR_TEX, src + expected_source)
        assert response.startswith(source_reply), f"{name}: imageblock readback differs"
        expected = b"".join(bytes(round(255 * sum(channel) / 8) for channel in zip(
            *(masked_colour(x + j, y) for j in range(5))))
            for y in range(height) for x in range(width))
        expected_bgra = b"".join(bytes((b, g, r, a)) for r, g, b, a in
                                 struct.iter_unpack("4B", expected))
        target_reply = response[len(source_reply):]
        assert target_reply == record(MR_TEX, dst + expected_bgra), "BGRA tile blur differs"
        bgra = target_reply[HEADER.size + len(dst):]
        capture_quartz_screenshot(output / variant, writer, width, height, bgra, expected,
                                  darwinuser, simlaunch, imgcmp)
        print(f"{name} and tile_simd_blur_5 match all {width * height} screenshot pixels", flush=True)


def capture_quartz_screenshot(base, writer, width, height, bgra, rgba, darwinuser, simlaunch, imgcmp):
    home = base / "devices"
    udid = "A0000000-0000-0000-0000-000000000001"
    device = home / udid
    frames = device / "frames"
    frames.mkdir(parents=True)
    executable = "/runtime/usr/libexec/backboardd"
    with subprocess.Popen([writer, frames, str(width), str(height), "--", executable],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as producer:
        producer.stdin.write(bgra)
        producer.stdin.flush()
        assert select.select([producer.stdout], [], [], 5)[0] and producer.stdout.read(1) == b"1"
        log = device / "launch.log"
        log.write_text(f"lshost: spawned {executable} pid {producer.pid}\n")
        simlaunch.publish_screenshot_state(device, udid, "quartz.test", str(frames), [width, height], None,
                                          frame_pid=producer.pid, log=str(log), executable=executable)
        dump = (frames / f"sfbframe-{producer.pid}-last.raw").read_bytes()
        stride = (width + 1) * 4
        assert dump == (struct.pack("<5I", 0x46424653, width, height, stride, 0x42475241)
                        + b"".join(bgra[i:i + width * 4] + bytes([0xa5]) * 4
                                   for i in range(0, len(bgra), width * 4)))
        screenshot = base / "screenshot.png"
        subprocess.run([sys.executable, "-IB", darwinuser / "simctl.py", "io", udid, "screenshot", screenshot],
                       env={**os.environ, "SIM_LAUNCH_HOME": str(home)}, check=True, timeout=5)
        assert imgcmp.read_png(screenshot) == (width, height, rgba)
        producer.stdin.close()
        assert producer.wait(timeout=5) == 0


def stop_host(host):
    if host.poll() is None:
        host.terminate()
    try:
        host.wait(timeout=5)
    except subprocess.TimeoutExpired:
        host.kill()
        host.wait()


def start_host(output, fifo, binary):
    host = subprocess.Popen([output / binary, fifo, "-1"], env={**os.environ, "INIX_AIR_MATSYNC": "scratch"})
    try:
        deadline = time.monotonic() + 10
        while not (fifo / "resp").exists():
            assert host.poll() is None, host.returncode
            if time.monotonic() >= deadline:
                raise TimeoutError("mtlhost did not create its FIFOs")
            time.sleep(.01)
    except BaseException:
        stop_host(host)
        raise
    return host


def check_frame_limit(output, fifo, op, size):
    host = start_host(output, fifo, "mtlhost")
    try:
        with (fifo / "req").open("wb", buffering=0) as req, (fifo / "resp").open("rb") as resp:
            req.write(HEADER.pack(op, 0, size))
            # Keep the request open and send only its header. The host must reply now.
            assert select.select([resp], [], [], 5)[0], "host waited for oversized payload"
            status, _, length = REPLY.unpack(resp.read(REPLY.size))
            assert status == -1 and b"exceeds frame limit" in resp.read(length)
        assert host.wait(timeout=5) == 0
    finally:
        stop_host(host)


def main():
    mode, output, *args = sys.argv[1:]
    output = Path(output).resolve()
    if mode == "icon-client":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        client = Client(output / "bridge717.so", Path(args[0]))
        check_icon_shaders(client, Path(args[1]), Path(args[2]))
        return
    if mode == "quartz-screenshot-client":
        check_quartz_screenshot(Client(output / "bridge717.so", Path(args[0])), Path(args[1]), Path(args[2]), Path(args[3]))
        return
    if mode == "rate-library":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        output.write_bytes(rate_map_library())
        return
    if mode == "rate-client":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        check_rate_map_pass(Client(output / "bridge717.so", Path(args[0])))
        return
    if mode == "quartz-client":
        check_quartz_tiles(Client(output / "bridge717.so", Path(args[0])), Path(args[1]))
        return
    if mode == "client":
        client = Client(output / "bridge717.so", Path(args[0]))
        check_function_wire(client, output / "t721.metallib")
        check_host(client, output / "t717.metallib")
        check_stitch(client)
        check_a8(client)
        check_texture_swizzle(client)
        check_visible_tables(client)
        check_direct_visible_link(client)
        check_mixed_colour(client)
        check_imageblock(client)
        check_implicit_tile(client, output)
        if "lvp_icd" in os.environ.get("VK_DRIVER_FILES", ""):
            check_native_half_shuffle(client)
        return
    with tempfile.TemporaryDirectory(prefix="bridge717-", dir=output) as temp:
        fifo = Path(temp)
        if mode == "legacy":
            check_legacy(Client(output / "bridge717.so", fifo), fifo)
            return

        assert mode in ("current", "icon", "quartz", "quartz-screenshot", "rate"), mode
        if mode == "current":
            check_frame_limit(output, fifo, MW_STITCH_LIB, 64 * 1024 * 1024 + 1)
            check_frame_limit(output, fifo, MW_STITCH_FN, 12 + 1024 * 4 + 1)
            check_frame_limit(output, fifo, MW_VISIBLE_FN, 12 + 1024 * 4 + 1)
            print("mtlhost rejects oversized stitch and visible stage frames from the header alone.")
            binary, client_mode, client_args = args[0] if args else "mtlhost", "client", ()
        elif mode == "rate":
            binary, client_mode, client_args = "mtlhost", "rate-client", ()
        elif mode == "quartz":
            assert len(args) == 1, "quartz mode requires the iOS 27 QuartzCore metallib"
            binary, client_mode, client_args = "mtlhost", "quartz-client", args
        elif mode == "quartz-screenshot":
            assert len(args) == 3, "quartz-screenshot mode requires the metallib, capture directory and writer"
            binary, client_mode, client_args = "mtlhost", "quartz-screenshot-client", args
        else:
            assert len(args) == 2, "icon mode requires IconRendering and RenderBox metallibs"
            binary, client_mode, client_args = "mtlhost", "icon-client", args
        host = start_host(output, fifo, binary)
        try:
            subprocess.run([sys.executable, "-IB", __file__, client_mode, output, fifo, *client_args],
                           check=True, timeout=300 if mode.startswith("quartz") else 55)
            assert host.wait(timeout=5) == 0
        finally:
            stop_host(host)


if __name__ == "__main__":
    main()
