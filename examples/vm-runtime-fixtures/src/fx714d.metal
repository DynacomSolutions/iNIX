// 10.INIX-714: the remaining constexpr sampler of CoreRE (min and mag filter field 2), tried as filter::bicubic; kept apart because the compiler may refuse it.
#include <metal_stdlib>
using namespace metal;

kernel void fx_smp_bicubic(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler s(address::clamp_to_edge, filter::bicubic);
    o[i] = t.sample(s, in[i] * 4.0f - 1.5f);
}

kernel void fx_smp_bicubic_px(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler s(coord::pixel, address::clamp_to_edge, filter::bicubic);
    o[i] = t.sample(s, in[i] * 16.0f);
}
