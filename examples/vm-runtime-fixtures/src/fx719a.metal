// 10.INIX-719: kernels for the translator's new constructs: unpack and pack of normalised integers, read() of a cube texture, and gathers through a coord::pixel
// constexpr sampler. Each kernel writes what it computed, so the Mac and Linux can be compared byte for byte. Compiled on the Mac by scripts/metal-linux/capture719.sh;
// Linux runs the library the Mac built, kept in docs/research/artifacts/inix-719/libs.
#include <metal_stdlib>
using namespace metal;

// Every byte value (threads 0-255 repeat one byte four times) and random words (the rest), to float and to half.
kernel void fx_unpack(device float4 *o [[buffer(0)]], const device uint *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    uint x = i < 256 ? i * 0x01010101u : i < 512 ? ((i - 256) * 257u) | ((65535u - (i - 256) * 257u) << 16) : in[i];
    o[3 * i + 0] = unpack_unorm4x8_to_float(x);
    o[3 * i + 1] = unpack_snorm4x8_to_float(x);
    o[3 * i + 2] = float4(unpack_unorm2x16_to_float(x), unpack_snorm2x16_to_float(x));
}

kernel void fx_unpack_h(device half4 *o [[buffer(0)]], const device uint *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    uint x = i < 256 ? i * 0x01010101u : in[i];
    o[3 * i + 0] = unpack_unorm4x8_to_half(x);
    o[3 * i + 1] = unpack_snorm4x8_to_half(x);
    o[3 * i + 2] = half4(unpack_unorm2x16_to_half(x), unpack_snorm2x16_to_half(x));
}

// Random floats in [-1.25, 1.25) and, for threads 0-255, the points half-way between two codes (k + 0.5) / 255 and (k + 0.5) / 127, rounded to float.
kernel void fx_pack(device uint4 *o [[buffer(0)]], const device float4 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    float k = float(i & 255);
    float4 v = i < 256 ? float4((k + 0.5f) / 255.0f, (k - 127.5f) / 127.0f, (k + 0.5f) / 65535.0f * 257.0f, -(k + 0.5f) / 127.0f) : in[i];
    o[i] = uint4(pack_float_to_unorm4x8(v), pack_float_to_snorm4x8(v), pack_float_to_unorm2x16(v.xy), pack_float_to_snorm2x16(v.zw));
}

kernel void fx_pack_h(device uint4 *o [[buffer(0)]], const device float4 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    half4 v = half4(in[i]);
    o[i] = uint4(pack_half_to_unorm4x8(v), pack_half_to_snorm4x8(v), pack_half_to_unorm2x16(v.xy), pack_half_to_snorm2x16(v.zw));
}

// read() of a 16x16 cube texture with two levels: every texel of level 0 (threads 0-1535), then every texel of level 1 (threads 1536-1919).
kernel void fx_cube_read(texturecube<float> t [[texture(0)]], device float4 *o [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    if (i < 1536) o[i] = t.read(uint2(i & 15, (i >> 4) & 15), i >> 8, 0);
    else if (i < 1920) { uint j = i - 1536; o[i] = t.read(uint2(j & 7, (j >> 3) & 7), j >> 6, 1); }
}

kernel void fx_cube_read_h(texturecube<half> t [[texture(0)]], device half4 *o [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    if (i < 1536) o[i] = t.read(ushort2(i & 15, (i >> 4) & 15), ushort(i >> 8), 0);
}

kernel void fx_cube_read_u(texturecube<uint, access::read> t [[texture(0)]], device uint4 *o [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    if (i < 1536) o[i] = t.read(uint2(i & 15, (i >> 4) & 15), i >> 8, 0);
}

// gather through coord::pixel samplers (positions from -2 to 18 texels), with an offset and other components.
kernel void fx_gather_px(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler sn(coord::pixel, address::clamp_to_edge, filter::nearest);
    constexpr sampler sl(coord::pixel, address::clamp_to_edge, filter::linear);
    float2 p = in[i] * 20.0f - 2.0f;
    o[4 * i + 0] = t.gather(sn, p);
    o[4 * i + 1] = t.gather(sn, p, int2(1, -1));
    o[4 * i + 2] = t.gather(sl, p, int2(0), component::y);
    o[4 * i + 3] = t.gather(sl, p, int2(-2, 3), component::w);
}

// A dispatch whose threadgroup counts come from a buffer (the plan's `indirect`): each thread writes where it is and what it sees.
kernel void fx_indirect(device uint4 *o [[buffer(0)]], uint3 tg [[threadgroups_per_grid]], uint3 tid [[thread_position_in_grid]], uint3 gid [[threadgroup_position_in_grid]],
                        uint3 tpg [[threads_per_threadgroup]]) {
    uint lin = tid.x + tid.y * tg.x * tpg.x;
    o[lin] = uint4(tid.x, tid.y, gid.x + 16 * gid.y, tg.x + 16 * tg.y);
}

// The filters' weights, from impulse textures (the plan's `impulse`): positions 6 to 8 texels in steps of 1/32, so the four impulses at 7 and 8 are in every footprint.
kernel void fx_bicubic_imp(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler s(address::clamp_to_edge, filter::bicubic);
    float2 u = float2(6.0f + float(i & 63) / 32.0f, 6.0f + float(i >> 6) / 32.0f);
    o[i] = t.sample(s, (u + 0.5f) / 16.0f);
}

kernel void fx_bicubic_imp_h(texture2d<half> t [[texture(0)]], device half4 *o [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler s(address::clamp_to_edge, filter::bicubic);
    float2 u = float2(6.0f + float(i & 63) / 32.0f, 6.0f + float(i >> 6) / 32.0f);
    o[i] = t.sample(s, (u + 0.5f) / 16.0f);
}

kernel void fx_linear_imp_h(texture2d<half> t [[texture(0)]], device half4 *o [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler s(address::clamp_to_edge, filter::linear);
    float2 u = float2(6.0f + float(i & 63) / 32.0f, 6.0f + float(i >> 6) / 32.0f) + float2(float(i & 7), float((i >> 3) & 7)) / 4096.0f;
    o[i] = t.sample(s, (u + 0.5f) / 16.0f);
}
