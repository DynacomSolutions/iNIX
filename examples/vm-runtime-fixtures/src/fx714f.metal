// 10.INIX-714: depth textures, which CoreRE samples (sample_depth_2d[_array], sample_compare_depth_2d, read_depth_2d_array, gather_depth_2d). Each kernel reads a depth32Float
// texture of depths in [0, 1) that the harness fills by a blit; positions run from -0.125 to 1.125, the compare references from 0 to 1.
#include <metal_stdlib>
using namespace metal;

kernel void fx_dsmp(depth2d<float> d [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler n(filter::nearest);
    constexpr sampler l(filter::linear);
    float2 p = in[i] * 1.25f - 0.125f;
    o[i] = float4(d.sample(n, p), d.sample(l, p), d.read(uint2(in[i] * 16.0f)), d.sample(n, p, int2(1, -1)));
}

kernel void fx_dcmp(depth2d<float> d [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler cl(compare_func::less, filter::linear);
    constexpr sampler cn(compare_func::less_equal);
    constexpr sampler cg(compare_func::greater, filter::linear, address::clamp_to_edge);
    float2 p = in[i] * 1.25f - 0.125f; float r = in[i].y;
    o[i] = float4(d.sample_compare(cl, p, r), d.sample_compare(cn, p, r), d.sample_compare(cg, p, r), d.sample_compare(cl, p, r, int2(-1, 2)));
}

kernel void fx_dgather(depth2d<float> d [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler n(filter::nearest);
    constexpr sampler cl(compare_func::less, filter::linear);
    float2 p = in[i] * 1.25f - 0.125f;
    o[2 * i + 0] = d.gather(n, p);
    o[2 * i + 1] = d.gather_compare(cl, p, in[i].y);
}

kernel void fx_darr(depth2d_array<float> d [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler n(filter::nearest);
    constexpr sampler l(filter::linear);
    constexpr sampler c(compare_func::less);
    float2 p = in[i] * 1.25f - 0.125f; uint s = i % 4;
    o[i] = float4(d.sample(n, p, s), d.sample(l, p, s), d.read(uint2(in[i] * 16.0f), s), d.sample_compare(c, p, s, in[i].y));
}
