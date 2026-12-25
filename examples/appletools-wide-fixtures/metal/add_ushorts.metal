#include <metal_stdlib>
using namespace metal;

kernel void add_ushorts(device const ushort *a [[buffer(0)]],
               device const ushort *b [[buffer(1)]],
               device ushort *out [[buffer(2)]],
               uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}
