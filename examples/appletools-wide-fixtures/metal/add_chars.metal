#include <metal_stdlib>
using namespace metal;

kernel void add_chars(device const char *a [[buffer(0)]],
               device const char *b [[buffer(1)]],
               device char *out [[buffer(2)]],
               uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}
