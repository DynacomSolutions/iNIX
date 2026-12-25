#include <metal_stdlib>
using namespace metal;

kernel void add_float4s(device const float4 *a [[buffer(0)]],
               device const float4 *b [[buffer(1)]],
               device float4 *out [[buffer(2)]],
               uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}
