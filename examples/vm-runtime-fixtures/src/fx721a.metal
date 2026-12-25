// 10.INIX-721: first file of the call-arity fixture (fx721.h). Arg1 is the short struct here and Arg2 the long one; fx721b.metal has them the other way round.
// scripts/metal-linux/capture721.sh compiles both with -c and links them into one library, fx721.metallib.
#include "fx721.h"
struct Arg1 { float4 a; float3 b; float3 c; float2 d; half4 e;
              void put(thread Put721 &p) const { p.f(a); p.f(b); p.f(c); p.f(d); p.f(e); } };
struct Arg2 { float4 a; float3 b; float3 c; float4 t; float2 d; float2 f; half4 e; uint g;
              void put(thread Put721 &p) const { p.f(a); p.f(b); p.f(c); p.f(t); p.f(d); p.f(f); p.f(e); p.f(g); } };
kernel void fx_arity_a1(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg1 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float3(5, 6, 7) + in[1]; a.c = float3(8, 9, 10) + in[2]; a.d = float2(11, 12) + in[3];
    a.e = half4(13, 14, 15, 16) + half(in[4]);
    o[i] = probe721(a, float3(17, 18, 19) + in[5]);
}
kernel void fx_arity_a2(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg2 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float3(5, 6, 7) + in[1]; a.c = float3(8, 9, 10) + in[2]; a.t = float4(11, 12, 13, 14) + in[3];
    a.d = float2(15, 16) + in[4]; a.f = float2(17, 18) + in[5]; a.e = half4(19, 20, 21, 22) + half(in[6]); a.g = 23 + uint(in[7]);
    o[i] = probe721(a, float3(24, 25, 26) + in[8]);
}
// Arg3: a prefix of fx721b.metal's Arg3, so the arguments both calls have in common are the same types (only the count differs). Arg4: the same count, other types.
struct Arg3 { float4 a; float2 b;
              void put(thread Put721 &p) const { p.f(a); p.f(b); } };
struct Arg4 { float4 a; uint g; float2 b;
              void put(thread Put721 &p) const { p.f(a); p.f(g); p.f(b); } };
kernel void fx_arity_a3(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg3 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float2(5, 6) + in[1];
    o[i] = probe721(a, float3(7, 8, 9) + in[2]);
}
kernel void fx_arity_a4(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg4 a; a.a = float4(1, 2, 3, 4) + in[0]; a.g = 5 + uint(in[1]); a.b = float2(6, 7) + in[2];
    o[i] = probe721(a, float3(8, 9, 10) + in[3]);
}
// Arg5 is the short struct here (fx721b.metal's is long): fx721b.metal's kernel and fragment function call the kept short instantiation with more arguments.
struct Arg5 { float4 a; float2 b;
              void put(thread Put721 &p) const { p.f(a); p.f(b); } };
kernel void fx_arity_a5(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg5 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float2(5, 6) + in[1];
    o[i] = probe721(a, float3(7, 8, 9) + in[2]);
}
// Arg6 and big721: a large struct result. The short Arg6 is here and the kept instantiation matches fx_arity_a6; fx721b.metal's long Arg6 clashes (fx_arity_b6).
struct Arg6 { float4 a; float2 b;
              void put(thread Put721 &p) const { p.f(a); p.f(b); } };
kernel void fx_arity_a6(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg6 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float2(5, 6) + in[1];
    Big721 r = big721(a, float3(7, 8, 9) + in[2]);
    o[i] = r.p;
}
struct VOut721 { float4 pos [[position]]; float2 uv; };
vertex VOut721 fx_arity_v(uint vid [[vertex_id]], const device float2 *p [[buffer(0)]]) { VOut721 o; o.pos = float4(p[vid], 0, 1); o.uv = p[vid] * 0.5 + 0.5; return o; }
