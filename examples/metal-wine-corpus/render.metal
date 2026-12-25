#include <metal_stdlib>
using namespace metal;

struct VOut { float4 position [[position]]; float2 uv; };

vertex VOut vtx(uint vid [[vertex_id]], constant float4 *verts [[buffer(0)]]) {
    VOut o;
    o.position = float4(verts[vid].xy, 0.0, 1.0);
    o.uv = verts[vid].zw;
    return o;
}

fragment float4 frag(VOut in [[stage_in]], texture2d<float> tex [[texture(0)]], sampler s [[sampler(0)]]) {
    return tex.sample(s, in.uv);
}
