// 10.INIX-714: sampling with an explicit level, a bias, gradients and a minimum level clamp on a mipmapped texture; cube, cube array and 1D textures; integer texels;
// texture queries of those types. The plan's textures are mipmapped (16x16, 5 levels) with random texels in every level; the plan's sampler is linear between levels.
#include <metal_stdlib>
using namespace metal;

kernel void fx_lod(texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                   uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    float l = in[i].x * 4.5f;
    o[4 * i + 0] = t.sample(s, p, level(l));
    o[4 * i + 1] = t.sample(s, p, level(2.0f), int2(1, -2));
    o[4 * i + 2] = t.sample(s, p, gradient2d(float2(in[i].y * 0.3f, 0.0f), float2(0.0f, in[i].x * 0.2f)));
    o[4 * i + 3] = t.sample(s, p, min_lod_clamp(1.5f));
}

kernel void fx_lod_h(texture2d<half> t [[texture(0)]], sampler s [[sampler(0)]], device half4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                     uint i [[thread_position_in_grid]]) {
    float2 p = in[i] * 1.25f - 0.125f;
    o[i] = t.sample(s, p, level(in[i].y * 3.0f));
}

kernel void fx_lod_q(texture2d<float> t [[texture(0)]], texturecube<float> c [[texture(1)]], texture1d<float> e [[texture(2)]], device uint *o [[buffer(0)]],
                     uint i [[thread_position_in_grid]]) {
    o[0] = t.get_num_mip_levels(); o[1] = t.get_width(2); o[2] = t.get_height(3);
    o[3] = c.get_width(); o[4] = c.get_num_mip_levels(); o[5] = e.get_width(); o[6] = c.get_height(1); o[7] = 0;
}

kernel void fx_cube(texturecube<float> c [[texture(1)]], sampler s [[sampler(0)]], device float4 *o [[buffer(0)]], const device float4 *in [[buffer(1)]],
                    uint i [[thread_position_in_grid]]) {
    float3 d = in[i].xyz * 2.0f - 1.0f;
    o[2 * i + 0] = c.sample(s, d, level(0.0f));
    o[2 * i + 1] = c.sample(s, d, level(in[i].w * 3.0f));
}

kernel void fx_cube_n(texturecube<half> c [[texture(1)]], device half4 *o [[buffer(0)]], const device float4 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler nearest;
    o[i] = c.sample(nearest, in[i].xyz * 2.0f - 1.0f);
}

kernel void fx_cube_a(texturecube_array<half> c [[texture(3)]], sampler s [[sampler(0)]], device half4 *o [[buffer(0)]], const device float4 *in [[buffer(1)]],
                      uint i [[thread_position_in_grid]]) {
    o[i] = c.sample(s, in[i].xyz * 2.0f - 1.0f, i & 1, level(in[i].w * 2.0f));
}

kernel void fx_1d(texture1d<float> e [[texture(2)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    constexpr sampler linear(filter::linear);
    constexpr sampler nearest;
    o[2 * i + 0] = e.sample(linear, in[i].x * 1.25f - 0.125f);
    o[2 * i + 1] = e.sample(nearest, in[i].y);
}

kernel void fx_int(texture2d<uint> u [[texture(4)]], texture2d<int> si [[texture(5)]], device uint4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                   uint i [[thread_position_in_grid]]) {
    constexpr sampler nearest;
    o[3 * i + 0] = u.sample(nearest, in[i]);
    o[3 * i + 1] = uint4(si.sample(nearest, in[i], int2(1, 1)));
    o[3 * i + 2] = uint4(si.read(uint2(in[i] * 16.0f)));
}

kernel void fx_int16(texture2d<ushort> u [[texture(6)]], texture2d<short> si [[texture(7)]], device ushort4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]],
                     uint i [[thread_position_in_grid]]) {
    uint2 q = uint2(in[i] * 16.0f);
    o[2 * i + 0] = u.read(q);
    o[2 * i + 1] = ushort4(si.read(q));
}
