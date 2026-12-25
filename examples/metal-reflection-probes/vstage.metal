#include <metal_stdlib>
using namespace metal;
struct S1 { float4 a [[attribute(0)]]; };
struct S2 { float4 a [[attribute(0)]]; float4 b [[attribute(1)]]; };
struct S3 { float3 a [[attribute(0)]]; float2 b [[attribute(1)]]; };
struct S4 { uchar4 c [[attribute(0)]]; short2 d [[attribute(1)]]; half h [[attribute(2)]]; int i [[attribute(3)]]; uint4 u [[attribute(4)]]; };
struct S5 { float4 a [[attribute(2)]]; float2 b [[attribute(5)]]; };
struct S6 { float a [[attribute(0)]]; float b [[attribute(1)]]; float c [[attribute(2)]]; };
struct S7 { float4 a [[attribute(0)]]; float4 b [[attribute(1)]]; float4 c [[attribute(2)]]; float4 d [[attribute(3)]]; float4 e [[attribute(4)]]; float4 f [[attribute(5)]]; float4 g [[attribute(6)]]; float4 h [[attribute(7)]]; float4 i [[attribute(8)]]; };
struct O { float4 position [[position]]; };
vertex O v_s1(S1 in [[stage_in]]) { O o; o.position = in.a; return o; }
vertex O v_s2(S2 in [[stage_in]]) { O o; o.position = in.a + in.b; return o; }
vertex O v_s2b(S2 in [[stage_in]]) { O o; o.position = in.b; return o; }
vertex O v_s3(S3 in [[stage_in]]) { O o; o.position = float4(in.a, in.b.x); return o; }
vertex O v_s4(S4 in [[stage_in]]) { O o; o.position = float4(in.c) + float4(in.d.x, in.h, in.i, 0) + float4(in.u); return o; }
vertex O v_s5(S5 in [[stage_in]]) { O o; o.position = in.a + in.b.x; return o; }
vertex O v_s6(S6 in [[stage_in]]) { O o; o.position = float4(in.a, in.b, in.c, 1); return o; }
vertex O v_s7(S7 in [[stage_in]]) { O o; o.position = in.a + in.b + in.c + in.d + in.e + in.f + in.g + in.h + in.i; return o; }
vertex O v_s8(S1 in [[stage_in]], constant float4 &k [[buffer(1)]], uint vid [[vertex_id]]) { O o; o.position = in.a * k + vid; return o; }
vertex O v_s9(S3 in [[stage_in]], constant float4 *k [[buffer(3)]]) { O o; o.position = k[0]; return o; }
kernel void k_s1(device float *o [[buffer(0)]], S2 in [[stage_in]], uint i [[thread_position_in_grid]]) { o[i] = in.a.x + in.b.y; }
