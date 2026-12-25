#include <metal_stdlib>
using namespace metal;

constant bool useBias [[function_constant(0)]];
constant float gain [[function_constant(1)]];

kernel void scaled(device float *io [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    float v = io[i] * gain;
    if (useBias) v += 1.0;
    io[i] = v;
}
