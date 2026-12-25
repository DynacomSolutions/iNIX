// 10.INIX-714: texel offsets that are not constants (as MPSImage's filters have them, from loop counters), and a texture whose index is a function-constant expression
// (as CoreRE binds them). Kept apart from fx714a.metal so that a construct the compiler refuses cannot cost the other fixtures. See fx714a.metal for the inputs.
#include <metal_stdlib>
using namespace metal;

kernel void fx_off_dyn(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                       const device int *k [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    int2 off = int2(k[i] & 15, (k[i] >> 4) & 15) - 8;
    o[2 * i + 0] = t.sample(s, p, off);
    float4 acc = 0.0f;
#pragma clang loop unroll(disable)
    for (int d = -3; d <= 3; d++) acc += t.sample(s, p, int2(d, 1 - d));
    o[2 * i + 1] = acc;
}

kernel void fx_gather_dyn(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                          const device int *k [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    int2 off = int2(k[i] & 15, (k[i] >> 4) & 15) - 8;
    o[i] = t.gather(s, p, off, component::y);
}

constant int fc_slot [[function_constant(3)]];
constant int tex_slot = fc_slot + 1;
kernel void fx_fc_slot(texture2d<float> a [[texture(0)]], texture2d<float> b [[texture(tex_slot)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                       uint i [[thread_position_in_grid]]) {
    constexpr sampler nearest;
    o[i] = a.sample(nearest, in[i]) - b.sample(nearest, in[i]);
}
