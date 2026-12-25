// 10.INIX-721: shared by fx721a.metal and fx721b.metal. A helper template that takes a struct by value and a float3 by value and returns a struct, kept out of line.
// Both files instantiate it on structs of the same name with different members (an ODR clash across files, which the metal linker does not report). The library
// keeps one instantiation, so the other file's call passes a different number of arguments than the kept definition has parameters.
// The kernels fill their argument from in[] (all zeros in the plan): component k gets the value k + 1, so each word of the result names the argument it came from.
#include <metal_stdlib>
using namespace metal;
struct Probe721 { uint w[28]; };
struct Put721 {
    thread Probe721 &r; uint n;
    void f(float x) { r.w[n++] = as_type<uint>(x); }
    void f(float2 v) { f(v.x); f(v.y); }
    void f(float3 v) { f(v.x); f(v.y); f(v.z); }
    void f(float4 v) { f(v.x); f(v.y); f(v.z); f(v.w); }
    void f(half4 v) { for (int k = 0; k < 4; k++) r.w[n++] = 0x10000u | uint(as_type<ushort>(v[k])); }
    void f(uint x) { r.w[n++] = 0x20000000u | x; }
};
// every scalar of the parameters in order, then 0xFFFFFFFF
template <typename T> __attribute__((noinline)) Probe721 probe721(T a, float3 e) {
    Probe721 r; for (int k = 0; k < 28; k++) r.w[k] = 0xFFFFFFFFu;
    Put721 p{r, 0}; a.put(p); p.f(e); return r;
}
// A large struct result (1 KB: the compiler may return it through a pointer argument, `sret`, and copy the words out of that stack slot): probe721 plus padding. fx_arity_a6/b6.
struct Big721 { Probe721 p; uint pad[228]; };
template <typename T> __attribute__((noinline)) Big721 big721(T a, float3 e) {
    Big721 r; for (int k = 0; k < 228; k++) r.pad[k] = 0xA0000000u + k;
    for (int k = 0; k < 28; k++) r.p.w[k] = 0xFFFFFFFFu;
    Put721 p{r.p, 0}; a.put(p); p.f(e); return r;
}
