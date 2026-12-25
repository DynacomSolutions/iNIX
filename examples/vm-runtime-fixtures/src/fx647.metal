// 4.INIX-647: measures Apple's texture filtering: the weights and arithmetic of a linear sample at sub-texel positions, a nearest sample at texel edges, the half result of
// a sample, and the texture coordinate a fragment receives from a quad. Each kernel also writes the coordinate it sampled at, so the model is fitted to the exact input.
// The texture is 16x16 rgba8Unorm with random texels (dumped by the harness); the plan's sampler is linear with clamp to edge.
// Compiled on the Mac by scripts/metal-linux/capture647.sh; Linux runs the library the Mac built, kept in docs/research/artifacts/inix-647/libs.
#include <metal_stdlib>
using namespace metal;

// x from 2.5 to 6.5 texels in steps of 1/1024 texel, y on a texel centre: one weight only.
kernel void fx_filt_x(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], device float2 *c [[buffer(2)]],
                      uint i [[thread_position_in_grid]]) {
    float2 p = float2(2.5f + float(i) * (1.0f / 1024.0f), 5.5f) * 0.0625f;
    c[i] = p; o[i] = t.sample(s, p);
}

kernel void fx_filt_y(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], device float2 *c [[buffer(2)]],
                      uint i [[thread_position_in_grid]]) {
    float2 p = float2(5.5f, 2.5f + float(i) * (1.0f / 1024.0f)) * 0.0625f;
    c[i] = p; o[i] = t.sample(s, p);
}

// Random positions over the whole texture and a little beyond (clamping), both weights at once.
kernel void fx_filt_r(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                      device float2 *c [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    c[i] = p; o[i] = t.sample(s, p);
}

// The same through a half texture: how the filtered value is rounded to half.
kernel void fx_filt_rh(texture2d<half> t [[texture(0)]], sampler s [[sampler(0)]], device half4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                       device float2 *c [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    c[i] = p; o[i] = t.sample(s, p);
}

// constexpr samplers: the default (nearest) at random positions and at positions within 1/256 texel of a texel edge, and a linear one, as SwiftUI's Layer uses.
kernel void fx_filt_n(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], device float2 *c [[buffer(2)]],
                      device float4 *o2 [[buffer(3)]], device float4 *o3 [[buffer(4)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler nearest;
    constexpr sampler linear(filter::linear);
    float2 p = in[i] * 1.25f - 0.125f;
    c[i] = p; o[i] = t.sample(nearest, p);
    float e = float(int(i & 255) - 128) * (1.0f / 32768.0f);   // -1/256 .. +1/256 texel around the edge between texels 7 and 8
    float2 q = float2(8.0f + e, 3.5f + float(i >> 8) * (1.0f / 16.0f)) * 0.0625f;
    o2[i] = t.sample(nearest, q);
    o3[i] = t.sample(linear, p);
}

// The interpolated texture coordinate of GPUImage's quad (its oneInputVertex), and the fragment position, at every pixel of a 32x32 target.
struct VIO {
    float4 position [[position]];
    float2 textureCoordinate [[user(texturecoord)]];
};
fragment half4 fx_vary(VIO in [[stage_in]], device float4 *o [[buffer(0)]]) {
    uint2 q = uint2(in.position.xy);
    o[q.y * 32 + q.x] = float4(in.textureCoordinate, in.position.xy);
    return half4(0.0h, 0.0h, 0.0h, 1.0h);
}
