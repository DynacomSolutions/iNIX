// 4.INIX-169 fixture: a real shader (compute, vertex and fragment) compiled by Apple's metal.exe through the pipeline stand-in.
#include <metal_stdlib>
using namespace metal;

struct VOut { float4 position [[position]]; float2 uv; };

kernel void scale_add(device const float *a [[buffer(0)]], device const float *b [[buffer(1)]], device float *out [[buffer(2)]],
                      constant float &k [[buffer(3)]], uint i [[thread_position_in_grid]]) {
    out[i] = a[i] * k + b[i];
}

vertex VOut tri_vertex(uint vid [[vertex_id]]) {
    const float2 p[3] = {float2(-1, -1), float2(3, -1), float2(-1, 3)};
    VOut o; o.position = float4(p[vid], 0, 1); o.uv = p[vid] * 0.5 + 0.5; return o;
}

fragment float4 tri_fragment(VOut in [[stage_in]], texture2d<float> tex [[texture(0)]], sampler s [[sampler(0)]]) {
    return tex.sample(s, in.uv);
}
