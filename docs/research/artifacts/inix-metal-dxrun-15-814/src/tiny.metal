#include <metal_stdlib>
using namespace metal;
kernel void add_arrays(device const float* a [[buffer(0)]], device const float* b [[buffer(1)]], device float* r [[buffer(2)]], uint i [[thread_position_in_grid]]) { r[i] = a[i] + b[i]; }
