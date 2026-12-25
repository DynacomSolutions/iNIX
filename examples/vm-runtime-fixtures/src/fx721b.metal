// 10.INIX-721: second file of the call-arity fixture (fx721.h, fx721a.metal): Arg1 is the long struct here and Arg2 the short one.
#include "fx721.h"
struct Arg1 { float4 a; float3 b; float3 c; float4 t; float2 d; float2 f; half4 e; uint g;
              void put(thread Put721 &p) const { p.f(a); p.f(b); p.f(c); p.f(t); p.f(d); p.f(f); p.f(e); p.f(g); } };
struct Arg2 { float4 a; float3 b; float3 c; float2 d; half4 e;
              void put(thread Put721 &p) const { p.f(a); p.f(b); p.f(c); p.f(d); p.f(e); } };
kernel void fx_arity_b1(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg1 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float3(5, 6, 7) + in[1]; a.c = float3(8, 9, 10) + in[2]; a.t = float4(11, 12, 13, 14) + in[3];
    a.d = float2(15, 16) + in[4]; a.f = float2(17, 18) + in[5]; a.e = half4(19, 20, 21, 22) + half(in[6]); a.g = 23 + uint(in[7]);
    o[i] = probe721(a, float3(24, 25, 26) + in[8]);
}
kernel void fx_arity_b2(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg2 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float3(5, 6, 7) + in[1]; a.c = float3(8, 9, 10) + in[2]; a.d = float2(11, 12) + in[3];
    a.e = half4(13, 14, 15, 16) + half(in[4]);
    o[i] = probe721(a, float3(17, 18, 19) + in[5]);
}
struct Arg3 { float4 a; float2 b; float3 c; float d;
              void put(thread Put721 &p) const { p.f(a); p.f(b); p.f(c); p.f(d); } };
struct Arg4 { float4 a; float g; uint2 b;
              void put(thread Put721 &p) const { p.f(a); p.f(g); p.f(b.x); p.f(b.y); } };
kernel void fx_arity_b3(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg3 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float2(5, 6) + in[1]; a.c = float3(7, 8, 9) + in[2]; a.d = 10 + in[3];
    o[i] = probe721(a, float3(11, 12, 13) + in[4]);
}
kernel void fx_arity_b4(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    Arg4 a; a.a = float4(1, 2, 3, 4) + in[0]; a.g = 5 + in[1]; a.b = uint2(6, 7) + uint(in[2]);
    o[i] = probe721(a, float3(8, 9, 10) + in[3]);
}
struct Arg5 { float4 a; float3 b; float2 c; half4 d; uint e;
              void put(thread Put721 &p) const { p.f(a); p.f(b); p.f(c); p.f(d); p.f(e); } };
// A store before the clashing call and one after it, into an output that starts with random bytes: which of them the Mac makes.
kernel void fx_arity_b5(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    o[2 * i].w[0] = 0x5EF0A000u + i;
    Arg5 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float3(5, 6, 7) + in[1]; a.c = float2(8, 9) + in[2]; a.d = half4(10, 11, 12, 13) + half(in[3]);
    a.e = 14 + uint(in[4]);
    Probe721 r = probe721(a, float3(15, 16, 17) + in[5]);
    o[2 * i].w[1] = 0x5EF0B000u + i;
    o[2 * i + 1] = r;
}
// A large struct result through the clash (fx721.h Big721): a store before the call, one after it, and the words copied out of the result (a stack slot when the result is returned through a pointer).
struct Arg6 { float4 a; float2 b; float3 c; float d;
              void put(thread Put721 &p) const { p.f(a); p.f(b); p.f(c); p.f(d); } };
kernel void fx_arity_b6(device Probe721 *o [[buffer(0)]], const device float *in [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    o[2 * i].w[0] = 0x5EF0C000u + i;
    Arg6 a; a.a = float4(1, 2, 3, 4) + in[0]; a.b = float2(5, 6) + in[1]; a.c = float3(7, 8, 9) + in[2]; a.d = 10 + in[3];
    Big721 r = big721(a, float3(11, 12, 13) + in[4]);
    o[2 * i].w[1] = 0x5EF0D000u + i;
    o[2 * i + 1] = r.p;
    o[2 * i].w[2] = r.pad[0];
}
// The same clash in a fragment function (rendered over a cleared target): what the Mac draws.
struct VOut721 { float4 pos [[position]]; float2 uv; };
fragment float4 fx_arity_f5(VOut721 in [[stage_in]]) {
    Arg5 a; a.a = float4(in.uv, 0.25, 1); a.b = float3(in.uv.yx, 0.5); a.c = in.uv; a.d = half4(0.125h); a.e = 3;
    Probe721 r = probe721(a, float3(0.75, in.uv));
    return float4(as_type<float>(r.w[0]), as_type<float>(r.w[1]), as_type<float>(r.w[4]), 1);
}
