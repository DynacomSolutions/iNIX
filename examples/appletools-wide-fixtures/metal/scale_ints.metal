#include <metal_stdlib>
using namespace metal;

kernel void scale_ints(device const int *a [[buffer(0)]],
                       device int *out [[buffer(1)]],
                       constant int &k [[buffer(2)]],
                       uint i [[thread_position_in_grid]]) {
    out[i] = a[i] * k;
}
