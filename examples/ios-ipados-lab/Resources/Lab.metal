// 4.INIX-169: the lab's own shader, compiled to default.metallib by Apple's metal.exe through the pipeline stand-in (scripts/metal-wine).
#include <metal_stdlib>
using namespace metal;

kernel void lab_fill(device float *out [[buffer(0)]], constant float &value [[buffer(1)]], uint i [[thread_position_in_grid]]) {
    out[i] = value;
}

vertex float4 lab_vertex(uint vid [[vertex_id]]) {
    const float2 p[3] = {float2(-1, -1), float2(3, -1), float2(-1, 3)};
    return float4(p[vid], 0, 1);
}
