#include <metal_stdlib>
using namespace metal;

kernel void add_shorts(device const short *a [[buffer(0)]],
               device const short *b [[buffer(1)]],
               device short *out [[buffer(2)]],
               uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}
