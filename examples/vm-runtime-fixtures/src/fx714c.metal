// 10.INIX-714: the constexpr samplers CoreRE and MPSImage use and the translator could not decode: repeat and mirrored repeat, mipmap filters, anisotropy and clamp to zero.
// One kernel per sampler, so the AIR state word of each is known from the source. Positions run from -1.5 to 2.5 in each axis, so every address mode is exercised.
// The texture is 16x16 rgba8Unorm with random texels and one mip level.
#include <metal_stdlib>
using namespace metal;

#define FX(name, ...) \
kernel void name(texture2d<float> t [[texture(0)]], device float4 *o [[buffer(0)]], const device float2 *in [[buffer(1)]], uint i [[thread_position_in_grid]]) { \
    constexpr sampler s(__VA_ARGS__); \
    o[i] = t.sample(s, in[i] * 4.0f - 1.5f); \
}
FX(fx_smp_edge_lin_mipn, address::clamp_to_edge, filter::linear, mip_filter::nearest)
FX(fx_smp_edge_near_mipn, address::clamp_to_edge, filter::nearest, mip_filter::nearest)
FX(fx_smp_mirror_lin_mipn, address::mirrored_repeat, filter::linear, mip_filter::nearest)
FX(fx_smp_repeat_lin_mipl, address::repeat, filter::linear, mip_filter::linear)
FX(fx_smp_repeat_lin_mipn, address::repeat, filter::linear, mip_filter::nearest)
FX(fx_smp_repeat_near_mipn, address::repeat, filter::nearest, mip_filter::nearest)
FX(fx_smp_repeat_lin, address::repeat, filter::linear)
FX(fx_smp_edge_lin_mipl, address::clamp_to_edge, filter::linear, mip_filter::linear)
FX(fx_smp_edge_lin_mipl_a16, address::clamp_to_edge, filter::linear, mip_filter::linear, max_anisotropy(16))
FX(fx_smp_repeat_lin_mipl_a8, address::repeat, filter::linear, mip_filter::linear, max_anisotropy(8))
FX(fx_smp_zero_lin_mipn, address::clamp_to_zero, filter::linear, mip_filter::nearest)
FX(fx_smp_mirror_near, address::mirrored_repeat, filter::nearest)
