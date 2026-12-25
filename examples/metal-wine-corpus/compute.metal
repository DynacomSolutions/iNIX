#include <metal_stdlib>
using namespace metal;

kernel void add_arrays(device const float *a [[buffer(0)]],
                       device const float *b [[buffer(1)]],
                       device float *out [[buffer(2)]],
                       uint i [[thread_position_in_grid]]) {
    out[i] = a[i] + b[i];
}

kernel void reduce_sum(device const float *in [[buffer(0)]],
                       device float *out [[buffer(1)]],
                       threadgroup float *scratch [[threadgroup(0)]],
                       uint tid [[thread_index_in_threadgroup]],
                       uint gid [[threadgroup_position_in_grid]],
                       uint n [[threads_per_threadgroup]]) {
    scratch[tid] = in[gid * n + tid];
    threadgroup_barrier(mem_flags::mem_threadgroup);
    for (uint s = n / 2; s > 0; s >>= 1) {
        if (tid < s) scratch[tid] += scratch[tid + s];
        threadgroup_barrier(mem_flags::mem_threadgroup);
    }
    if (tid == 0) out[gid] = scratch[0];
}
