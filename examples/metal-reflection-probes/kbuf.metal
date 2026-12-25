#include <metal_stdlib>
using namespace metal;
struct S { float a; float4 b; };
kernel void k_buf(device float *a [[buffer(0)]], const device float *b [[buffer(1)]], constant float &c [[buffer(2)]], constant float4 &d [[buffer(3)]], constant S &s [[buffer(4)]], device S *t [[buffer(5)]], constant int *e [[buffer(6)]], device atomic_uint *at [[buffer(7)]], threadgroup float *tg [[threadgroup(0)]], threadgroup float4 *tg2 [[threadgroup(1)]], uint i [[thread_position_in_grid]]) { a[i] = b[i] + c + d.x + s.a + t[0].a + e[0]; tg[i] = 0; tg2[0] = 0; atomic_fetch_add_explicit(at, 1, memory_order_relaxed); }
kernel void k_buf2(device half *a [[buffer(0)]], device int *b [[buffer(1)]], device uchar *c [[buffer(2)]], device float2 *d [[buffer(3)]], device float3 *e [[buffer(4)]], device float4x4 *f [[buffer(5)]], constant uint &g [[buffer(6)]], constant bool &h [[buffer(7)]], uint i [[thread_position_in_grid]]) { a[i] = 1; b[i] = g; c[i] = h; d[i] = 1; e[i] = 1; f[i] = float4x4(1); }
