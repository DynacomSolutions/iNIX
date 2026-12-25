#include <metal_stdlib>
using namespace metal;

kernel void scale_floats(device const float *a [[buffer(0)]],
                         device float *out [[buffer(1)]],
                         constant float &k [[buffer(2)]],
                         uint i [[thread_position_in_grid]]) {
    out[i] = a[i] * k;
}
