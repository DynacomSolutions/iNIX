#include <metal_stdlib>
using namespace metal;
struct In { float x; float4 y; };
struct A1 { device float *p; constant float *q; texture2d<float, access::sample> t; sampler s; };
struct A2 { A1 inner; uint n; };
struct A3 { float x; uint2 y; device float4 *z; };
kernel void k_a1(constant A1 &a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a.p[i] = a.q[i]; }
kernel void k_a3(constant A3 &a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a.z[i] = a.x; }
kernel void k_a2(constant A2 &a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a.inner.p[i] = a.n; }
kernel void k_a4(device A1 *a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a[0].p[i] = 1; }
struct A5 { float x; uint y; };
struct A6 { float4 v; device float *p; constant float *c; };
struct A7 { texture2d<float, access::read> r; texture2d<float, access::write> w; texture2d<float, access::read_write> rw; };
kernel void k_a5(constant A5 &a [[buffer(0)]], device float *o [[buffer(1)]], uint i [[thread_position_in_grid]]) { o[i] = a.x + a.y; }
kernel void k_a6(constant A6 &a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a.p[i] = a.v.x + a.c[i]; }
kernel void k_a7(constant A7 &a [[buffer(0)]], uint2 i [[thread_position_in_grid]]) { a.w.write(a.r.read(i), i); a.rw.write(a.rw.read(i), i); }
kernel void k_a8(device A5 *a [[buffer(0)]], constant A5 &b [[buffer(1)]], uint i [[thread_position_in_grid]]) { a[i].x = b.x; }
