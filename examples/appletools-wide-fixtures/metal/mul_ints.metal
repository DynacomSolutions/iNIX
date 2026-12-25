#include <metal_stdlib>
using namespace metal;

kernel void mul_ints(device const int *a [[buffer(0)]],
               device const int *b [[buffer(1)]],
               device int *out [[buffer(2)]],
               uint i [[thread_position_in_grid]]) {
    out[i] = a[i] * b[i];
}
