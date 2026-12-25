#include <metal_stdlib>
using namespace metal;

kernel void add_uchars(device const uchar *a [[buffer(0)]],
               device const uchar *b [[buffer(1)]],
               device uchar *out [[buffer(2)]],
               uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}
