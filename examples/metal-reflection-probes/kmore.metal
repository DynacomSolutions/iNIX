#include <metal_stdlib>
using namespace metal;
struct KIn { float2 a [[attribute(0)]]; float b [[attribute(1)]]; };
kernel void k_stagein(device float *o [[buffer(0)]], KIn in [[stage_in]], uint i [[thread_position_in_grid]]) { o[i] = in.a.x + in.b; }
[[max_total_threads_per_threadgroup(64)]] kernel void k_mtt(device float *o [[buffer(0)]], uint i [[thread_position_in_grid]]) { o[i] = 1; }
kernel void k_const(constant float *p [[buffer(1)]], device float *o [[buffer(2)]], uint i [[thread_position_in_grid]]) { o[i] = p[i]; }
kernel void k_tg(device float *o [[buffer(0)]], threadgroup float *t [[threadgroup(0)]], threadgroup uint *u [[threadgroup(1)]], uint i [[thread_index_in_threadgroup]]) { t[i] = i; u[i] = i; threadgroup_barrier(mem_flags::mem_threadgroup); o[i] = t[0] + u[0]; }
kernel void k_texarr(texture2d_array<float, access::write> w [[texture(0)]], texture3d<float, access::read> r3 [[texture(1)]], texturecube<float, access::sample> c [[texture(2)]], sampler s [[sampler(0)]], uint3 i [[thread_position_in_grid]]) { w.write(r3.read(i) + c.sample(s, float3(0)), i.xy, i.z); }
struct VIn2 { float4 pos [[attribute(0)]]; };
struct VOut2 { float4 position [[position]]; float4 colour [[user(foo)]]; };
vertex VOut2 v_user(VIn2 in [[stage_in]], constant float4x4 &m [[buffer(1)]]) { VOut2 o; o.position = m * in.pos; o.colour = in.pos; return o; }
[[early_fragment_tests]] fragment float4 f_user(VOut2 in [[stage_in]], texture2d<float> t [[texture(0)]], sampler s [[sampler(0)]], constant float4 &c [[buffer(0)]], device float *dbg [[buffer(1)]]) { dbg[0] = 1; return in.colour * c + t.sample(s, in.position.xy); }
fragment float4 f_rog(float4 p [[position]], texture2d<float, access::read_write> t [[texture(0), raster_order_group(0)]]) { return t.read(uint2(p.xy)); }
