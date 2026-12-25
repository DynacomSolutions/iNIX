#include <metal_stdlib>
using namespace metal;
kernel void k_grid(device float *o [[buffer(0)]], uint3 a [[thread_position_in_grid]], uint3 b [[thread_position_in_threadgroup]], uint3 c [[threadgroup_position_in_grid]], uint3 d [[threads_per_threadgroup]], uint3 e [[threads_per_grid]], uint3 f [[threadgroups_per_grid]]) { o[a.x] = b.x + c.x + d.x + e.x + f.x; }
kernel void k_idx(device float *o [[buffer(0)]], uint a [[thread_index_in_threadgroup]], uint b [[thread_position_in_grid]], uint c [[threadgroup_position_in_grid]], uint d [[threads_per_threadgroup]], uint e [[threads_per_grid]], uint f [[threadgroups_per_grid]]) { o[b] = a + c + d + e + f; }
kernel void k_simd(device float *o [[buffer(0)]], uint a [[simdgroup_index_in_threadgroup]], uint b [[thread_index_in_simdgroup]], uint c [[threads_per_simdgroup]], uint d [[simdgroups_per_threadgroup]], uint e [[quadgroup_index_in_threadgroup]], uint f [[thread_index_in_quadgroup]]) { o[a] = b + c + d + e + f; }
kernel void k_ushort(device float *o [[buffer(0)]], ushort2 a [[thread_position_in_grid]], ushort2 b [[threads_per_threadgroup]], ushort2 c [[thread_position_in_threadgroup]]) { o[a.x] = b.x + c.x; }
kernel void k_uint2(device float *o [[buffer(0)]], uint2 a [[thread_position_in_grid]], uint2 b [[threads_per_threadgroup]], uint2 c [[threadgroup_position_in_grid]]) { o[a.x] = b.x + c.x; }
