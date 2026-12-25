// 4.INIX-169: the probe's own shader, compiled to default.metallib by Apple's metal.exe through the pipeline stand-in (scripts/metal-wine).
#include <metal_stdlib>
using namespace metal;

kernel void add_arrays(device const float *a [[buffer(0)]], device const float *b [[buffer(1)]], device float *out [[buffer(2)]], uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}

fragment float4 fill_colour(constant float4 &colour [[buffer(0)]]) {
    return colour;
}
