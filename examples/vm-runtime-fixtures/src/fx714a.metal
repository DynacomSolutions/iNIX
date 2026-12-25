// 10.INIX-714: the AIR constructs that CoreRE's and MPSImage's shaders use and the translator (scripts/metal-linux/air2spv.py) did not take before: texel offsets on sample
// and gather, gathers, LLVM 23's float literals, and arguments and outputs that depend on function constants. Each kernel writes what it computed, so the Mac and Linux can be
// compared byte for byte. The texture is 16x16 rgba8Unorm (or rgba16Float for the half kernels) with random texels; the plan's sampler is linear with clamp to edge.
// Compiled on the Mac by scripts/metal-linux/capture714.sh; Linux runs the library the Mac built, kept in docs/research/artifacts/inix-714/libs.
#include <metal_stdlib>
using namespace metal;

// Constant offsets through the plan's (runtime) linear sampler: the offset moves the 2x2 footprint by whole texels.
kernel void fx_off_l(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                     uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    o[4 * i + 0] = t.sample(s, p, int2(-8, 7));
    o[4 * i + 1] = t.sample(s, p, int2(3, -2));
    o[4 * i + 2] = t.sample(s, p, int2(1, 0));
    o[4 * i + 3] = t.sample(s, p, int2(0, -1));
}

// Constant offsets through constexpr samplers (nearest and linear) and a half texture.
kernel void fx_off_n(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler nearest;
    constexpr sampler linear(filter::linear);
    float2 p = in[i] * 1.25f - 0.125f;
    o[4 * i + 0] = t.sample(nearest, p, int2(2, 5));
    o[4 * i + 1] = t.sample(nearest, p, int2(-7, -1));
    o[4 * i + 2] = t.sample(linear, p, int2(4, -3));
    o[4 * i + 3] = t.sample(linear, p, int2(-1, 1));
}

kernel void fx_off_h(texture2d<half> t [[texture(0)]], sampler s [[sampler(0)]], device half4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                     uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    o[2 * i + 0] = t.sample(s, p, int2(5, -4));
    o[2 * i + 1] = t.sample(s, p, int2(-2, 2));
}

// Gathers: every component, without and with constant offsets.
kernel void fx_gather(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                      uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    o[4 * i + 0] = t.gather(s, p);
    o[4 * i + 1] = t.gather(s, p, int2(1, -1), component::y);
    o[4 * i + 2] = t.gather(s, p, int2(-3, 2), component::z);
    o[4 * i + 3] = t.gather(s, p, int2(0), component::w);
}

kernel void fx_gather_h(texture2d<half> t [[texture(0)]], sampler s [[sampler(0)]], device half4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                        uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    o[2 * i + 0] = t.gather(s, p, int2(2, 3), component::x);
    o[2 * i + 1] = t.gather(s, p, int2(-1, 0), component::w);
}

// Float constants that LLVM 23's llvm-dis prints as f0x..., +inf, -inf and +qnan, used as reduction seeds and limits.
kernel void fx_consts(device float *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    float x = in[i];
    float lo = FLT_MAX, hi = -FLT_MAX;
    lo = min(lo, x); hi = max(hi, x * 3.0f);
    o[8 * i + 0] = lo;
    o[8 * i + 1] = hi;
    o[8 * i + 2] = x > 0.5f ? INFINITY : -INFINITY;
    o[8 * i + 3] = x * as_type<float>(0xB0E73D3Du);
    o[8 * i + 4] = x + as_type<float>(0x3E9A209Bu);
    o[8 * i + 5] = x < 0.25f ? FLT_MAX : x;
    o[8 * i + 6] = float(half(x) * HALF_MAX);
    o[8 * i + 7] = x > 0.75f ? -FLT_MAX : FLT_MIN;
}

// Function constants: an argument that exists only when a constant is true, a constant that may be left out (is_function_constant_defined), and a predicate made
// from both, as CoreRE writes them. The plan gives fc_tex and fc_scale and leaves fc_extra out.
constant bool fc_tex [[function_constant(0)]];
constant bool fc_extra [[function_constant(1)]];
constant float fc_scale [[function_constant(2)]];
constant bool has_extra = is_function_constant_defined(fc_extra) && fc_extra;
constant bool has_scale = is_function_constant_defined(fc_scale);
constant float scale = has_scale ? fc_scale : 1.0f;
kernel void fx_fc(texture2d<float> t [[texture(0), function_constant(fc_tex)]], device float4 *e [[buffer(2), function_constant(has_extra)]],
                  device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler nearest;
    float4 r = float4(float(is_function_constant_defined(fc_extra)), float(has_scale), scale, 0.0f);
    if (fc_tex) r += t.sample(nearest, in[i]) * scale;
    if (has_extra) r += e[i];
    o[i] = r;
}
