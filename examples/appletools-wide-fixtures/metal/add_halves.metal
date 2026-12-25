#include <metal_stdlib>
using namespace metal;

kernel void add_halves(device const half *a [[buffer(0)]],
               device const half *b [[buffer(1)]],
               device half *out [[buffer(2)]],
               uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}
