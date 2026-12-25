// 4.INIX-644: simdgroup_matrix multiply-accumulate with half inputs, for the cooperative-matrix lowering (air2spv.py, INIX_AIR_MMA=coopmat).
// Built on Linux through the Wine Metal route (scripts/metal-wine/pipeline.py) and run by scripts/metal-linux/bench644.c. Threadgroups of 128 threads, four simdgroups, one tile each.
#include <metal_stdlib>
using namespace metal;

// One multiply-accumulate per tile, d = a * b + c: half inputs and a float accumulator (the shape of llama.cpp's flash attention and mul_mm).
kernel void fx644_round_hf(const device half *a [[buffer(0)]], const device half *b [[buffer(1)]], const device float *c [[buffer(2)]], device float *d [[buffer(3)]],
                           uint tg [[threadgroup_position_in_grid]], uint sg [[simdgroup_index_in_threadgroup]]) {
    uint t = (tg * 4 + sg) * 64;
    simdgroup_half8x8 ma, mb; simdgroup_float8x8 mc, md;
    simdgroup_load(ma, a + t, 8); simdgroup_load(mb, b + t, 8); simdgroup_load(mc, c + t, 8);
    simdgroup_multiply_accumulate(md, ma, mb, mc);
    simdgroup_store(md, d + t, 8);
}

// The same with a half accumulator and result.
kernel void fx644_round_hh(const device half *a [[buffer(0)]], const device half *b [[buffer(1)]], const device half *c [[buffer(2)]], device half *d [[buffer(3)]],
                           uint tg [[threadgroup_position_in_grid]], uint sg [[simdgroup_index_in_threadgroup]]) {
    uint t = (tg * 4 + sg) * 64;
    simdgroup_half8x8 ma, mb, mc, md;
    simdgroup_load(ma, a + t, 8); simdgroup_load(mb, b + t, 8); simdgroup_load(mc, c + t, 8);
    simdgroup_multiply_accumulate(md, ma, mb, mc);
    simdgroup_store(md, d + t, 8);
}

// Throughput: n rounds of two multiply-accumulates into one float accumulator per simdgroup.
kernel void fx644_bench(const device half *a [[buffer(0)]], const device half *b [[buffer(1)]], device float *d [[buffer(2)]], constant uint &n [[buffer(3)]],
                        uint tg [[threadgroup_position_in_grid]], uint sg [[simdgroup_index_in_threadgroup]]) {
    uint s = tg * 4 + sg, t = s * 128;
    simdgroup_half8x8 a0, a1, b0, b1; simdgroup_float8x8 acc = simdgroup_float8x8(0.0f);
    simdgroup_load(a0, a + t, 8); simdgroup_load(a1, a + t + 64, 8); simdgroup_load(b0, b + t, 8); simdgroup_load(b1, b + t + 64, 8);
    for (uint i = 0; i < n; i++) {
        simdgroup_multiply_accumulate(acc, a0, b0, acc);
        simdgroup_multiply_accumulate(acc, a1, b1, acc);
    }
    simdgroup_store(acc, d + s * 64, 8);
}
